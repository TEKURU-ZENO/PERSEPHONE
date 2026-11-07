"""
backend/python/compute/tumor_intelligence/intensity_model.py

Patient-specific tumor intensity simulator.

A hierarchical (population-informed) kinetic model of log-biomarker dynamics. The population
distribution is learned across patients by approximate empirical Bayes, then each patient's
parameters are the MAP estimate given only that patient's own history. Prediction therefore
works from a handful of visits and re-calibrates as new visits arrive.

Dynamics of y = log(PSA) between visits:
  on treatment:  dy/dt = -k_on  * (y - floor(t)),  floor(t) = f0 + rho * cumulative_on_years
  off treatment: dy/dt =  k_off * (T - y),         after a recovery lag of `lag_days`

`rho` is the resistance drift: how fast the on-treatment floor rises with cumulative exposure.
It accumulates across cycles, so the model keeps memory of treatment history.

PSA is a biomarker of tumor activity, not a direct measurement of tumor volume.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import least_squares

PARAM_NAMES = ["f0", "log_k_on", "delta_T", "log_k_off", "rho"]
DAYS_PER_YEAR = 365.25
PSA_EPSILON = 1e-4
# Values at or below this are treated as left-censored at the assay floor.
PSA_ASSAY_FLOOR = 0.1
LOG_RATE_BOUNDS = (-8.0, 0.0)
HORIZON_BINS = [(0.0, 90.0), (90.0, 180.0), (180.0, 365.0), (365.0, float("inf"))]

_INITIAL_THETA = np.array([np.log(0.5), np.log(0.03), 0.0, np.log(0.01), 0.5])
_INITIAL_COV = np.diag([4.0, 1.0, 1.0, 1.0, 1.0])


@dataclass
class PatientSeries:
    """Longitudinal record. `psa` is NaN at visits with no measurement."""

    patient_id: str
    cohort: str
    days: np.ndarray
    psa: np.ndarray
    on_treatment: np.ndarray
    cycle: np.ndarray

    def __post_init__(self) -> None:
        order = np.argsort(self.days, kind="stable")
        self.days = np.asarray(self.days, dtype=float)[order]
        self.psa = np.asarray(self.psa, dtype=float)[order]
        self.on_treatment = np.asarray(self.on_treatment, dtype=int)[order]
        self.cycle = np.asarray(self.cycle, dtype=int)[order]

    @property
    def observed(self) -> np.ndarray:
        return ~np.isnan(self.psa)

    @property
    def log_psa(self) -> np.ndarray:
        return np.log(self.psa + PSA_EPSILON)

    @property
    def baseline_log_psa(self) -> float:
        return float(self.log_psa[self.observed][0])

    def truncated(self, mask: np.ndarray) -> "PatientSeries":
        return PatientSeries(self.patient_id, self.cohort, self.days[mask], self.psa[mask],
                             self.on_treatment[mask], self.cycle[mask])


@dataclass
class PopulationPrior:
    mu: np.ndarray
    cov: np.ndarray
    sigma: float
    lag_days: float

    def to_dict(self) -> Dict:
        return {"mu": self.mu.tolist(), "cov": self.cov.tolist(), "sigma": self.sigma, "lag_days": self.lag_days,
                "param_names": PARAM_NAMES}

    @staticmethod
    def from_dict(raw: Dict) -> "PopulationPrior":
        return PopulationPrior(np.array(raw["mu"], float), np.array(raw["cov"], float), float(raw["sigma"]),
                               float(raw["lag_days"]))


def _advance(y: float, dt: float, on: int, time_in_phase: float, cum_on: float, theta: np.ndarray,
             baseline: float, lag: float) -> float:
    if dt <= 0.0:
        return y
    f0, log_k_on, delta_t, log_k_off, rho = theta
    k_on = np.exp(np.clip(log_k_on, *LOG_RATE_BOUNDS))
    k_off = np.exp(np.clip(log_k_off, *LOG_RATE_BOUNDS))
    if on:
        floor = f0 + rho * (cum_on + 0.5 * dt) / DAYS_PER_YEAR
        return floor + (y - floor) * np.exp(-k_on * dt)
    # Off treatment: drug effect persists during the recovery lag, then regrowth toward T.
    lag_part = min(dt, max(0.0, lag - time_in_phase))
    if lag_part > 0.0:
        floor = f0 + rho * cum_on / DAYS_PER_YEAR
        y = floor + (y - floor) * np.exp(-k_on * lag_part)
    regrowth = dt - lag_part
    if regrowth > 0.0:
        target = baseline + delta_t
        y = target + (y - target) * np.exp(-k_off * regrowth)
    return y


def rollout(theta: np.ndarray, series: PatientSeries, lag: float, anchors: Optional[np.ndarray] = None,
            start: int = 0, y_start: Optional[float] = None) -> np.ndarray:
    """
    Open-loop trajectory at every visit. At `anchors` the state is reset to the observed value.
    Visits before `start` only accumulate treatment exposure; the output there is NaN.
    """
    days, on = series.days, series.on_treatment
    log_psa = series.log_psa
    baseline = series.baseline_log_psa
    pred = np.full(len(days), np.nan)
    anchor_set = np.zeros(len(days), dtype=bool) if anchors is None else anchors
    y = np.nan
    cum_on, time_in_phase = 0.0, 0.0
    for i in range(len(days)):
        if i > 0:
            dt = max(0.0, days[i] - days[i - 1])
            state = int(on[i - 1])
            if i - 1 >= start and not np.isnan(y):
                y = _advance(y, dt, state, time_in_phase, cum_on, theta, baseline, lag)
            if state:
                cum_on += dt
            time_in_phase = time_in_phase + dt if on[i] == state else 0.0
        if i == start:
            y = float(log_psa[i]) if y_start is None else float(y_start)
        if anchor_set[i] and series.observed[i]:
            y = float(log_psa[i])
        if i >= start:
            pred[i] = y
    return pred


def cycle_anchors(series: PatientSeries) -> np.ndarray:
    """First observed visit of each cycle; those values are inputs, not targets."""
    anchors = np.zeros(len(series.days), dtype=bool)
    seen = set()
    for i, (cycle, is_obs) in enumerate(zip(series.cycle, series.observed)):
        if is_obs and cycle not in seen:
            seen.add(cycle)
            anchors[i] = True
    return anchors


def _first_observed(series: PatientSeries) -> int:
    return int(np.argmax(series.observed))


def _data_residuals(theta: np.ndarray, series: PatientSeries, sigma: float, lag: float,
                    anchors: np.ndarray, start: int) -> np.ndarray:
    pred = rollout(theta, series, lag, anchors, start)
    scored = series.observed & ~anchors & ~np.isnan(pred)
    res = (series.log_psa[scored] - pred[scored]) / sigma
    # Left-censoring: a prediction below the assay floor is consistent with a floor reading.
    censored = series.psa[scored] <= PSA_ASSAY_FLOOR
    floor = np.log(PSA_ASSAY_FLOOR + PSA_EPSILON)
    res[censored] = np.minimum(0.0, floor - pred[scored][censored]) / sigma
    return res


def fit_patient(series: PatientSeries, prior: PopulationPrior, warm_start: Optional[np.ndarray] = None
                ) -> Tuple[np.ndarray, np.ndarray]:
    """MAP estimate and Laplace covariance of a patient's parameters under the population prior."""
    anchors = cycle_anchors(series)
    start = _first_observed(series)
    chol = np.linalg.cholesky(np.linalg.inv(prior.cov))

    def residuals(theta: np.ndarray) -> np.ndarray:
        data = _data_residuals(theta, series, prior.sigma, prior.lag_days, anchors, start)
        return np.concatenate([data, chol.T @ (theta - prior.mu)])

    x0 = prior.mu if warm_start is None else warm_start
    sol = least_squares(residuals, x0, method="trf", x_scale=1.0, max_nfev=30, xtol=1e-4, ftol=1e-4)
    try:
        cov = np.linalg.inv(sol.jac.T @ sol.jac + 1e-8 * np.eye(len(x0)))
    except np.linalg.LinAlgError:
        cov = prior.cov.copy()
    return sol.x, cov


def fit_population(cohort: Sequence[PatientSeries], lag: float, n_iter: int = 4) -> Tuple[PopulationPrior, List[np.ndarray]]:
    """Approximate empirical Bayes: alternate patient MAPs and population moment updates."""
    prior = PopulationPrior(_INITIAL_THETA.copy(), _INITIAL_COV.copy(), 0.8, lag)
    thetas: List[np.ndarray] = [prior.mu.copy() for _ in cohort]
    for _ in range(n_iter):
        covs, sq_err, n_err = [], 0.0, 0
        for i, series in enumerate(cohort):
            thetas[i], cov = fit_patient(series, prior, thetas[i])
            covs.append(cov)
            res = _data_residuals(thetas[i], series, 1.0, lag, cycle_anchors(series), _first_observed(series))
            sq_err += float(np.sum(res ** 2))
            n_err += len(res)
        stacked = np.array(thetas)
        mu = stacked.mean(axis=0)
        cov = np.cov(stacked.T) + np.mean(covs, axis=0) + 1e-4 * np.eye(len(mu))
        prior = PopulationPrior(mu, cov, float(np.sqrt(sq_err / max(1, n_err))), lag)
    return prior, thetas


def select_lag(cohort: Sequence[PatientSeries], candidates: Sequence[float] = (0.0, 30.0, 60.0, 90.0)) -> float:
    """Chooses the recovery lag by lowest population residual on the training cohort only."""
    best_lag, best_sigma = candidates[0], float("inf")
    for lag in candidates:
        prior, _ = fit_population(cohort, lag, n_iter=2)
        if prior.sigma < best_sigma:
            best_lag, best_sigma = lag, prior.sigma
    return float(best_lag)


def horizon_bin(days_ahead: float) -> int:
    for i, (lo, hi) in enumerate(HORIZON_BINS):
        if lo <= days_ahead < hi:
            return i
    return len(HORIZON_BINS) - 1


def calibrate_intervals(abs_errors_by_bin: Sequence[Sequence[float]], levels: Sequence[float] = (0.8, 0.95)) -> Dict:
    """Split-conformal half-widths per forecast horizon, from errors on patients not used to fit."""
    table: Dict[str, List[float]] = {}
    for level in levels:
        widths = []
        for errs in abs_errors_by_bin:
            arr = np.sort(np.asarray(errs, dtype=float))
            if len(arr) == 0:
                widths.append(float("nan"))
                continue
            rank = min(len(arr) - 1, int(np.ceil((len(arr) + 1) * level)) - 1)
            widths.append(float(arr[rank]))
        # Uncertainty must not shrink with horizon; carry the last valid width forward.
        for i in range(len(widths)):
            prev = widths[i - 1] if i else float("nan")
            if np.isnan(widths[i]) or (not np.isnan(prev) and widths[i] < prev):
                widths[i] = prev
        table[f"{int(level * 100)}"] = widths
    return table


def forecast_errors(series: PatientSeries, theta: np.ndarray, lag: float, from_cycle: int = 2
                    ) -> List[Tuple[float, float]]:
    """(days_ahead, signed log error) for a forecast anchored at the first visit of `from_cycle`."""
    mask = series.cycle == from_cycle
    idx = np.where(mask & series.observed)[0]
    if len(idx) < 2:
        return []
    first = int(idx[0])
    pred = rollout(theta, series, lag, start=first)
    out = []
    for i in idx[1:]:
        out.append((float(series.days[i] - series.days[first]), float(series.log_psa[i] - pred[i])))
    return out


def floor_now(theta: np.ndarray, cum_on_days: float) -> float:
    return float(theta[0] + theta[4] * cum_on_days / DAYS_PER_YEAR)


def cumulative_on_days(series: PatientSeries) -> float:
    if len(series.days) < 2:
        return 0.0
    return float(np.sum(np.diff(series.days) * series.on_treatment[:-1]))
