"""
Hybrid neural ODE for cycle-2 PSA forecasts, as set out in research/preregistration/hybrid_ode.md.

Each patient keeps their own Lotka–Volterra parameters, fitted on cycle 1 only. A small network shared by all
patients adds a bounded per-capita correction to each population's rate:

    dS/dt = LV_S + 0.05 * S * N(z)[0]
    dR/dt = LV_R + 0.05 * R * N(z)[1]

The network is trained on training patients' cycle-2 forecasts and judged on held-out patients. Integration is a
fixed-step RK4 in PyTorch, so the correction can be learned by gradient descent; with the correction switched off it
reproduces the existing Lotka–Volterra simulator, which is checked before training.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from scipy.optimize import least_squares

from backend.python.compute.clinical_validation.calibration.benchmark_ias import _evaluate_progression_time, _simulate_single_pop
from backend.python.compute.clinical_validation.calibration.fit_ias import (
    EPSILON,
    _build_treatment_schedule,
    fit_ias_patient,
    simulate_lotka_volterra_psa,
)
from backend.python.compute.clinical_validation.calibration.ias_loader import IASPatient

TEST_SALT, VAL_SALT = "persephone-hybrid-ode-v1:", "persephone-hybrid-ode-val-v1:"
TEST_FRACTION, VAL_FRACTION = 0.40, 0.20
DT = 0.5
CORRECTION_SCALE = 0.05
FIT_RESTARTS, FIT_SEED, FIXED_F_R = 15, 42, 0.01


def _fraction(salt: str, patient: IASPatient) -> float:
    digest = hashlib.sha256(f"{salt}{patient.cohort}:{patient.patient_id}".encode()).hexdigest()
    return int(digest[:8], 16) / 16 ** 8


def split_of(patient: IASPatient) -> str:
    """"test", "val" (inner validation, from training) or "train"."""
    if _fraction(TEST_SALT, patient) < TEST_FRACTION:
        return "test"
    return "val" if _fraction(VAL_SALT, patient) < VAL_FRACTION else "train"


@dataclass
class Case:
    """Everything one patient's cycle-2 forecast needs, with cycle-1 information only in the model inputs."""
    patient_id: str
    cohort: str
    split: str
    params: Dict[str, float]  # Lotka–Volterra, fitted on cycle 1
    K: float  # from cycle-1 PSA only
    K_leaky: float  # the existing benchmark's K, from cycle-2 PSA; kept only to count where they differ
    v0: float
    schedule: List[Tuple[float, float, int]]
    t_obs: np.ndarray  # cycle-2 days from its first record
    psa_obs: np.ndarray
    duration: float
    lvcf: float
    c1_t: np.ndarray = field(repr=False, default=None)
    c1_psa: np.ndarray = field(repr=False, default=None)
    c1_schedule: List[Tuple[float, float, int]] = field(repr=False, default=None)
    prospective_only: bool = True
    observed_future_schedule: Optional[List[Tuple[float, float, int]]] = field(repr=False, default=None)


def dates_out_of_order(patient: IASPatient) -> bool:
    """True when a cycle's visit dates go backwards, a data-entry error (Bruchovsky patient 37's first cycle-2 visit).
    The existing benchmark failed on such a patient and left it out silently; here it is left out and reported."""
    # Every cycle is checked. On the IAS data this finds the same two patients as checking cycles 1 and 2 did
    # (Bruchovsky 16 and 37), so no earlier result changes.
    for cycle in sorted({m.cycle for m in patient.measurements}):
        days = [m.elapsed_days for m in patient.measurements if m.cycle == cycle]
        if any(b < a for a, b in zip(days, days[1:])):
            return True
    return False


def eligible(patient: IASPatient) -> bool:
    c1 = [m for m in patient.measurements if m.cycle == 1 and m.psa is not None and m.psa >= 0.0]
    c2 = [m for m in patient.measurements if m.cycle == 2 and m.psa is not None and m.psa >= 0.0]
    return len(c1) >= 4 and len(c2) >= 2 and not dates_out_of_order(patient)


def build_case(
    patient: IASPatient,
    fitted: Optional[Dict[str, float]] = None,
    fit_cycle: int = 1,
    *,
    prospective_only: bool = True,
) -> Case:
    """
    The forecast of cycle fit_cycle + 1 from a model of cycle fit_cycle (cycle 1 to 2 by default).
    When `prospective_only=True`, the cycle-2 treatment schedule uses ONLY the prespecified
    regimen status known at cycle-2 entry (t0) without leaking future PSA-triggered switches.
    """
    c1_records = [m for m in patient.measurements if m.cycle == fit_cycle]
    c2_records = [m for m in patient.measurements if m.cycle == fit_cycle + 1]
    c1_valid = [m for m in c1_records if m.psa is not None and m.psa >= 0.0]
    c2_valid = [m for m in c2_records if m.psa is not None and m.psa >= 0.0]
    t0 = c2_records[0].elapsed_days
    t_obs = np.array([m.elapsed_days - t0 for m in c2_valid], dtype=float)
    psa = np.array([m.psa for m in c2_valid], dtype=float)
    if fitted is None:
        fitted = fit_ias_patient(patient=patient, cycle_nums=[fit_cycle], n_restarts=FIT_RESTARTS, random_seed=FIT_SEED,
                                 run_profile_likelihood=False, fixed_f_R=FIXED_F_R).fitted_parameters
    t0_c1 = c1_records[0].elapsed_days
    obs_future_sched = _build_treatment_schedule(c2_records)
    dur_c2 = float(t_obs[-1]) if len(t_obs) else 1.0
    entry_status = int(c2_records[0].treatment_status) if c2_records else 1
    sched = [(0.0, max(1.0, dur_c2), entry_status)] if prospective_only else obs_future_sched
    return Case(
        patient_id=patient.patient_id, cohort=patient.cohort, split=split_of(patient), params=dict(fitted),
        K=max(200.0, 2.5 * float(max(m.psa for m in c1_valid))),
        K_leaky=max(200.0, 2.5 * float(np.max(psa))),
        v0=max(1e-2, float(psa[0])), schedule=sched, t_obs=t_obs, psa_obs=psa,
        duration=dur_c2, lvcf=float(c1_valid[-1].psa),
        c1_t=np.array([m.elapsed_days - t0_c1 for m in c1_valid], dtype=float),
        c1_psa=np.array([m.psa for m in c1_valid], dtype=float), c1_schedule=_build_treatment_schedule(c1_records),
        prospective_only=bool(prospective_only), observed_future_schedule=obs_future_sched,
    )


# ---------------------------------------------------------------------------------------------------------------
# Forecasts
# ---------------------------------------------------------------------------------------------------------------

def lv_forecast(case: Case) -> np.ndarray:
    """The existing Lotka–Volterra simulator, with the cycle-1 K."""
    p = case.params
    _, s, r = simulate_lotka_volterra_psa(t_eval=case.t_obs, tx_schedule=case.schedule, r_S=p["alpha1"], r_R=p["alpha2"],
                                          K=case.K, k_S=p["ES"], k_R=0.0, a_SR=p["aSR"], a_RS=p["aRS"], f_R=p["f_R"], V_0=case.v0)
    return np.maximum(EPSILON, s + r)


def lvcf_forecast(case: Case) -> np.ndarray:
    return np.full_like(case.psa_obs, max(EPSILON, case.lvcf))


def single_exponential_forecast(case: Case) -> np.ndarray:
    """The existing single-population baseline, fitted on cycle 1, with the cycle-1 K."""
    def residual(x):
        pred = _simulate_single_pop(case.c1_t, case.c1_schedule, x[0], x[1], case.K, max(1e-2, float(case.c1_psa[0])))
        return np.log(case.c1_psa + EPSILON) - np.log(np.maximum(EPSILON, pred))

    fit = least_squares(residual, [0.05, 0.10], bounds=([0.005, 0.005], [0.25, 0.50]), max_nfev=100)
    return np.maximum(EPSILON, _simulate_single_pop(case.t_obs, case.schedule, fit.x[0], fit.x[1], case.K, case.v0))


class Correction(torch.nn.Module):
    """N(z): 4 -> 16 -> 16 -> 2, tanh throughout, so each correction is within ±CORRECTION_SCALE per day."""

    def __init__(self):
        super().__init__()
        self.net = torch.nn.Sequential(torch.nn.Linear(4, 16), torch.nn.Tanh(), torch.nn.Linear(16, 16), torch.nn.Tanh(),
                                       torch.nn.Linear(16, 2), torch.nn.Tanh())

    def forward(self, z):
        return self.net(z)


class Batch:
    """Event-aligned variable-dt RK4 integrator in PyTorch so treatment switches and observations are exact."""

    def __init__(self, cases: Sequence[Case]):
        self.cases = list(cases)
        max_dur = max(float(c.duration) for c in self.cases)
        # Collect sorted union of half-day grid points, ALL treatment switch boundaries, and ALL observation times
        pts = set(np.round(np.arange(int(np.ceil(max_dur / DT)) + 1) * DT, 6).tolist())
        for c in self.cases:
            for (s, e, _) in c.schedule:
                if 0.0 <= s <= max_dur:
                    pts.add(round(float(s), 6))
                if 0.0 <= e <= max_dur:
                    pts.add(round(float(e), 6))
            for tv in c.t_obs:
                if 0.0 <= tv <= max_dur:
                    pts.add(round(float(tv), 6))
        mesh = np.array(sorted(pts), dtype=np.float64)
        self.mesh = mesh
        self.dt_steps = torch.tensor(np.diff(mesh), dtype=torch.float32)
        steps = len(mesh)
        B = len(self.cases)
        tx = np.zeros((B, steps - 1), dtype=np.float32)
        since = np.zeros((B, steps - 1), dtype=np.float32)
        for b, c in enumerate(self.cases):
            for i in range(steps - 1):
                t_mid = 0.5 * (mesh[i] + mesh[i + 1])
                current = None
                for (start, end, status) in c.schedule:
                    if start - 1e-9 <= t_mid < end - 1e-9:
                        current = (start, status)
                        break
                if current is None:
                    current = (c.schedule[-1][0], c.schedule[-1][2]) if c.schedule else (0.0, 0)
                tx[b, i] = current[1]
                since[b, i] = (mesh[i] - current[0]) / 365.0
        self.tx, self.since, self.steps = torch.tensor(tx), torch.tensor(since), steps
        key = lambda k: torch.tensor([c.params[k] for c in self.cases], dtype=torch.float32)
        self.rS, self.rR, self.kS = key("alpha1"), key("alpha2"), key("ES")
        self.aSR, self.aRS, self.fR = key("aSR"), key("aRS"), key("f_R")
        self.K = torch.tensor([c.K for c in self.cases], dtype=torch.float32)
        v0 = torch.tensor([c.v0 for c in self.cases], dtype=torch.float32)
        self.S0, self.R0 = (1.0 - self.fR) * v0, self.fR * v0
        mesh_idx = {round(float(v), 6): k for k, v in enumerate(mesh)}
        self.obs_index_full = [np.array([mesh_idx[round(float(tv), 6)] for tv in c.t_obs], dtype=int) for c in self.cases]
        self.obs_index = [idx[1:] for idx in self.obs_index_full]
        self.obs_log = [torch.tensor(np.log(c.psa_obs[1:] + EPSILON), dtype=torch.float32) for c in self.cases]

    def simulate(self, model: Optional[Correction]) -> torch.Tensor:
        """Total PSA (S + R) at every event-aligned mesh node, shape [patients, steps]."""
        S, R = self.S0.clone(), self.R0.clone()
        out = [S + R]
        for i in range(self.steps - 1):
            tx, since = self.tx[:, i], self.since[:, i]
            dt = self.dt_steps[i]

            def rhs(s, r):
                s, r = torch.clamp(s, min=0.0), torch.clamp(r, min=0.0)
                ds = self.rS * s * (1.0 - (s + self.aSR * r) / self.K) - self.kS * tx * s
                dr = self.rR * r * (1.0 - (r + self.aRS * s) / self.K)
                if model is not None:
                    z = torch.stack([torch.log1p(s) / 5.0, torch.log1p(r) / 5.0, tx, since], dim=1)
                    n = model(z) * CORRECTION_SCALE
                    ds = ds + s * n[:, 0]
                    dr = dr + r * n[:, 1]
                return ds, dr

            k1s, k1r = rhs(S, R)
            k2s, k2r = rhs(S + 0.5 * dt * k1s, R + 0.5 * dt * k1r)
            k3s, k3r = rhs(S + 0.5 * dt * k2s, R + 0.5 * dt * k2r)
            k4s, k4r = rhs(S + dt * k3s, R + dt * k3r)
            S = torch.clamp(S + dt / 6.0 * (k1s + 2 * k2s + 2 * k3s + k4s), min=0.0)
            R = torch.clamp(R + dt / 6.0 * (k1r + 2 * k2r + 2 * k3r + k4r), min=0.0)
            out.append(S + R)
        return torch.stack(out, dim=1)

    def scored(self, total: torch.Tensor) -> List[torch.Tensor]:
        return [torch.log(torch.clamp(total[b, idx], min=EPSILON) + EPSILON) for b, idx in enumerate(self.obs_index)]

    def loss(self, model: Optional[Correction]) -> torch.Tensor:
        preds = self.scored(self.simulate(model))
        return torch.stack([((p - o) ** 2).mean() for p, o in zip(preds, self.obs_log)]).mean()

    def rmse(self, model: Optional[Correction]) -> np.ndarray:
        with torch.no_grad():
            preds = self.scored(self.simulate(model))
        return np.array([float(torch.sqrt(((p - o) ** 2).mean())) for p, o in zip(preds, self.obs_log)])

    def forecasts(self, model: Optional[Correction]) -> List[np.ndarray]:
        """Full forecast at each patient's exact observation times (index 0 included)."""
        with torch.no_grad():
            total = self.simulate(model).numpy()
        return [np.maximum(EPSILON, total[b, self.obs_index_full[b]]) for b in range(len(self.cases))]


def integrator_check(cases: Sequence[Case]) -> Dict[str, float]:
    """With the correction off, the event-aligned RK4 grid MUST match scipy at BOTH median and max discrepancy."""
    batch = Batch(cases)
    grid = batch.forecasts(None)
    diffs = np.concatenate([np.abs(np.log(g[1:] + EPSILON) - np.log(lv_forecast(c)[1:] + EPSILON)) for g, c in zip(grid, cases)])
    return {
        "median_abs_log_difference": round(float(np.median(diffs)), 5),
        "max_abs_log_difference": round(float(np.max(diffs)), 5),
        "points": int(len(diffs)),
        "passed": bool(np.median(diffs) < 0.01 and np.max(diffs) < 0.05),
    }


def train_correction(train: Sequence[Case], val: Sequence[Case], seed: int, max_epochs: int = 200, patience: int = 30,
                     log=None) -> Tuple[Correction, List[Dict[str, float]]]:
    """One ensemble member: Adam (lr 3e-3, weight decay 1e-4), early stopping on inner-validation mean RMSE."""
    torch.manual_seed(seed)
    model = Correction()
    optimiser = torch.optim.Adam(model.parameters(), lr=3e-3, weight_decay=1e-4)
    train_batch, val_batch = Batch(train), Batch(val)
    best, best_state, since_best, history = float("inf"), None, 0, []
    for epoch in range(max_epochs):
        optimiser.zero_grad()
        loss = train_batch.loss(model)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimiser.step()
        val_rmse = float(val_batch.rmse(model).mean())
        history.append({"epoch": epoch, "train_mse": round(float(loss), 5), "val_mean_rmse": round(val_rmse, 5)})
        if log and epoch % 20 == 0:
            log(f"seed {seed} epoch {epoch}: train MSE {float(loss):.4f}, validation mean RMSE {val_rmse:.4f}")
        if val_rmse < best - 1e-5:
            best, since_best = val_rmse, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            since_best += 1
            if since_best >= patience:
                break
    model.load_state_dict(best_state)
    return model, history


def ensemble_forecasts(models: Sequence[Correction], cases: Sequence[Case]) -> List[np.ndarray]:
    """Each member's forecast, averaged in log-PSA."""
    batch = Batch(cases)
    per_model = [batch.forecasts(m) for m in models]
    return [np.exp(np.mean([np.log(f[b] + EPSILON) for f in per_model], axis=0)) for b in range(len(cases))]


def correction_size(models: Sequence[Correction], cases: Sequence[Case]) -> Dict[str, float]:
    """Mean |correction| per day, and as a share of the patients' mean Lotka–Volterra growth rates."""
    batch = Batch(cases)
    sizes = []
    with torch.no_grad():
        for m in models:
            S, R = batch.S0, batch.R0
            z = torch.stack([torch.log1p(S) / 5.0, torch.log1p(R) / 5.0, batch.tx[:, 0], batch.since[:, 0]], dim=1)
            sizes.append(float((m(z) * CORRECTION_SCALE).abs().mean()))
    mean_rate = float(np.mean([(c.params["alpha1"] + c.params["alpha2"]) / 2 for c in cases]))
    return {"mean_abs_correction_per_day": round(float(np.mean(sizes)), 5), "mean_lv_growth_rate_per_day": round(mean_rate, 5),
            "share_of_lv_rate": round(float(np.mean(sizes)) / mean_rate, 3) if mean_rate else None}


def metrics(case: Case, forecast: np.ndarray) -> Dict[str, float]:
    """The existing benchmark's measures on the scored points (index 1 onward)."""
    obs, pred = case.psa_obs[1:], forecast[1:]
    t = case.t_obs[1:]
    rmse = float(np.sqrt(np.mean((np.log(obs + EPSILON) - np.log(pred + EPSILON)) ** 2)))
    peak_obs = float(np.max(obs))
    t_nadir_obs, _ = _evaluate_progression_time(t, obs, case.duration)
    t_nadir_pred, _ = _evaluate_progression_time(t, pred, case.duration)
    return {"log_psa_rmse": round(rmse, 4), "peak_psa_mape": round(abs(float(np.max(pred)) - peak_obs) / max(1e-2, peak_obs) * 100.0, 2),
            "time_to_nadir_error_days": round(abs(t_nadir_pred - t_nadir_obs), 1)}
