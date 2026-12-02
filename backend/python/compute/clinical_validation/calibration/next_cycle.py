"""
Next-cycle PSA forecasts, as set out in research/preregistration/next_cycle.md.

Pairs forecast cycle c+1 from a model fitted on cycle c. Besides the single exponential (SE) and per-patient
Lotka–Volterra (LV), this adds a mixed-effects Lotka–Volterra (ME), after the time-varied mixed-effect generative
Lotka–Volterra model the founding paper cites: each patient's parameters are pulled toward the population's, which
steadies parameters that PSA alone cannot identify.
"""
from __future__ import annotations

import hashlib
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import least_squares

from backend.python.compute.clinical_validation.calibration import hybrid_ode as H
from backend.python.compute.clinical_validation.calibration.fit_ias import (
    EPSILON,
    _build_treatment_schedule,
    load_model_params,
    simulate_lotka_volterra_psa,
)
from backend.python.compute.clinical_validation.calibration.ias_loader import IASPatient

PARAMS = ("alpha1", "alpha2", "ES", "aRS", "aSR")
CV_SALT, ES_SALT = "persephone-next-cycle-cv-v1:", "persephone-next-cycle-es-v1:"
FOLDS, ES_FRACTION = 5, 0.20
STACK_GRID = tuple(round(0.05 * i, 2) for i in range(21))


def _u(salt: str, patient_key: str) -> float:
    return int(hashlib.sha256(f"{salt}{patient_key}".encode()).hexdigest()[:8], 16) / 16 ** 8


def patient_key(case_or_patient) -> str:
    return f"{case_or_patient.cohort}:{case_or_patient.patient_id}"


def fold_of(key: str) -> int:
    return min(FOLDS - 1, int(FOLDS * _u(CV_SALT, key)))


def early_stopping_patient(key: str) -> bool:
    return _u(ES_SALT, key) < ES_FRACTION


def valid(patient: IASPatient, cycle: int):
    return [m for m in patient.measurements if m.cycle == cycle and m.psa is not None and m.psa >= 0.0]


def pair_cycles(patient: IASPatient) -> List[int]:
    """Fit cycles c with a usable forecast of c+1."""
    if H.dates_out_of_order(patient):
        return []
    cycles = sorted({m.cycle for m in patient.measurements if m.cycle and m.cycle > 0})
    return [c for c in cycles if len(valid(patient, c)) >= 4 and len(valid(patient, c + 1)) >= 2]


# ---------------------------------------------------------------------------------------------------------------
# Mixed-effects Lotka–Volterra
# ---------------------------------------------------------------------------------------------------------------

def population_prior(fits: Sequence[Dict[str, float]]) -> Dict[str, Tuple[float, float]]:
    """Mean and standard deviation of each log-parameter across patients' unpenalised fits."""
    prior = {}
    for name in PARAMS:
        logs = np.log([max(1e-9, f[name]) for f in fits])
        prior[name] = (float(np.mean(logs)), float(max(np.std(logs), 1e-3)))
    return prior


def fit_mixed_effects(patient: IASPatient, cycle: int, prior: Dict[str, Tuple[float, float]], seed: int = 42,
                      restarts: int = H.FIT_RESTARTS) -> Dict[str, float]:
    """The LV fit of fit_ias_patient on one cycle, with residuals (log θ − μ)/σ pulling toward the population."""
    records = [m for m in patient.measurements if m.cycle == cycle]
    valid_records = [m for m in records if m.psa is not None and m.psa >= 0.0]
    t0 = records[0].elapsed_days
    schedule = _build_treatment_schedule(records)
    t_obs = np.array([m.elapsed_days - t0 for m in valid_records], dtype=float)
    psa = np.array([m.psa for m in valid_records], dtype=float)
    v0 = max(1e-2, float(psa[0]))
    K = max(200.0, 2.5 * float(np.max(psa)))
    spec = load_model_params()
    lb = np.array([spec[n]["range"][0] for n in PARAMS], dtype=float)
    ub = np.array([spec[n]["range"][1] for n in PARAMS], dtype=float)
    mu = np.array([prior[n][0] for n in PARAMS])
    sd = np.array([prior[n][1] for n in PARAMS])

    def residuals(x):
        _, s, r = simulate_lotka_volterra_psa(t_eval=t_obs, tx_schedule=schedule, r_S=x[0], r_R=x[1], K=K, k_S=x[2],
                                              k_R=0.0, a_SR=x[4], a_RS=x[3], f_R=H.FIXED_F_R, V_0=v0)
        data = np.log(psa + EPSILON) - np.log(np.maximum(EPSILON, s + r))
        return np.concatenate([data, (np.log(x) - mu) / sd])

    rng = np.random.default_rng(seed)
    starts = [np.clip(np.exp(mu), lb, ub)] + [lb + (ub - lb) * rng.uniform(0.05, 0.95, size=len(lb)) for _ in range(restarts - 1)]
    best, best_loss = None, float("inf")
    for x0 in starts:
        try:
            res = least_squares(residuals, x0, bounds=(lb, ub), ftol=1e-5, xtol=1e-5, gtol=1e-5, max_nfev=300)
        except Exception:
            continue
        loss = float(np.sum(res.fun ** 2))
        if loss < best_loss:
            best, best_loss = res, loss
    if best is None:
        raise RuntimeError(f"Mixed-effects fit failed for patient {patient.patient_id}, cycle {cycle}")
    return {**{n: float(v) for n, v in zip(PARAMS, best.x)}, "f_R": H.FIXED_F_R}


# ---------------------------------------------------------------------------------------------------------------
# Forecasts and scoring
# ---------------------------------------------------------------------------------------------------------------

def stack(ode: np.ndarray, se: np.ndarray, w: float) -> np.ndarray:
    """w × log(ODE) + (1 − w) × log(SE), back on the PSA scale."""
    return np.exp(w * np.log(ode + EPSILON) + (1.0 - w) * np.log(se + EPSILON))


def rmse(case: H.Case, forecast: np.ndarray) -> float:
    return H.metrics(case, forecast)["log_psa_rmse"]


def patient_mean(keys: Sequence[str], values: Sequence[float]) -> float:
    """Each patient's mean over their pairs, then the mean over patients."""
    by: Dict[str, List[float]] = {}
    for k, v in zip(keys, values):
        by.setdefault(k, []).append(v)
    return float(np.mean([np.mean(v) for v in by.values()]))


def best_stack_weight(keys: Sequence[str], ode: Sequence[np.ndarray], se: Sequence[np.ndarray],
                      cases: Sequence[H.Case]) -> Tuple[float, float]:
    """The grid weight with the lowest patient-mean RMSE, and that RMSE."""
    scored = [(patient_mean(keys, [rmse(c, stack(o, s, w)) for c, o, s in zip(cases, ode, se)]), w) for w in STACK_GRID]
    best = min(scored)
    return best[1], best[0]
