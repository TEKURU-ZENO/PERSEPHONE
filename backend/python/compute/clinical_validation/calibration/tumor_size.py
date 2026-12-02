"""
Tumour-size forecasts in the lung and bladder cohort, as set out in research/preregistration/tumor_size.md.

From a patient's first three lesion diameters, forecast the later ones. The models are a last-value baseline (LV), a
single exponential (SE), the regression-and-growth curve of Stein and colleagues (RG), a mixed-effects version of
it (ME), a learned correction on either (HR, HM) and a stack of the better hybrid with the baseline (ST).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from scipy.optimize import least_squares

from backend.python.compute.clinical_validation.calibration.tumor_size_loader import TumorSeries

TEST_SALT, CV_SALT, ES_SALT = "persephone-tumor-size-v1:", "persephone-tumor-size-cv-v1:", "persephone-tumor-size-es-v1:"
TEST_FRACTION, ES_FRACTION, FOLDS = 0.40, 0.20, 5
HISTORY, MIN_POINTS = 3, 5
RATE_BOUNDS = (1e-5, 0.05)
MEASUREMENT_SD = 0.1
CORRECTION_BOUND = 0.01
STEP_DAYS, HORIZON_DAYS = 7.0, 770.0
STACK_GRID = tuple(round(0.05 * i, 2) for i in range(21))
ARMS = ("Study_1_Arm_1", "Study_1_Arm_2", "Study_1_Arm_3", "Study_2_Arm_1", "Study_2_Arm_2", "Study_3_Arm_1",
        "Study_3_Arm_2", "Study_3_Arm_3", "Study_3_Arm_4", "Study_3_Arm_5", "Study_3_Arm_6", "Study_4_Arm_1",
        "Study_4_Arm_2", "Study_5_Arm_1")
BASE_FEATURES = 7


def _u(salt: str, key: str) -> float:
    return int(hashlib.sha256(f"{salt}{key}".encode()).hexdigest()[:8], 16) / 16 ** 8


def split_of(key: str) -> str:
    return "test" if _u(TEST_SALT, key) < TEST_FRACTION else "dev"


def fold_of(key: str) -> int:
    return min(FOLDS - 1, int(FOLDS * _u(CV_SALT, key)))


def early_stopping_patient(key: str) -> bool:
    return _u(ES_SALT, key) < ES_FRACTION


def to_y(diameter_mm):
    return np.log1p(np.maximum(0.0, np.asarray(diameter_mm, dtype=float)))


def to_mm(y):
    return np.expm1(np.maximum(0.0, np.asarray(y, dtype=float)))


@dataclass
class Case:
    key: str
    study: str
    arm: str
    t_hist: np.ndarray      # days since the first measurement, the 3 history points
    y_hist: np.ndarray
    t_fore: np.ndarray      # days since the first measurement, the points to forecast
    y_fore: np.ndarray
    first_day: float        # the first measurement's day relative to treatment start


def eligible(series: TumorSeries) -> bool:
    return len(series.days) >= MIN_POINTS


def build_case(series: TumorSeries) -> Case:
    t = np.array(series.days, dtype=float) - series.days[0]
    y = to_y(series.diameters_mm)
    return Case(key=series.key, study=series.study, arm=series.arm, t_hist=t[:HISTORY], y_hist=y[:HISTORY],
                t_fore=t[HISTORY:], y_fore=y[HISTORY:], first_day=float(series.days[0]))


# ---------------------------------------------------------------------------------------------------------------
# Baselines and the regression-and-growth curve
# ---------------------------------------------------------------------------------------------------------------

def last_value_forecast(case: Case, t: Optional[np.ndarray] = None) -> np.ndarray:
    return np.full(len(case.t_fore if t is None else t), case.y_hist[-1])


def se_line(case: Case) -> Tuple[float, float]:
    slope, intercept = np.polyfit(case.t_hist, case.y_hist, 1)
    return float(slope), float(intercept)


def single_exponential_forecast(case: Case, t: Optional[np.ndarray] = None) -> np.ndarray:
    slope, intercept = se_line(case)
    return np.maximum(0.0, intercept + slope * (case.t_fore if t is None else t))


def rg_diameter(t, d0: float, k: float, g: float) -> np.ndarray:
    t = np.asarray(t, dtype=float)
    return np.maximum(0.0, d0 * (np.exp(-k * t) + np.exp(g * t) - 1.0))


def rg_y(t, params: Dict[str, float]) -> np.ndarray:
    return np.log1p(rg_diameter(t, params["d0"], params["k"], params["g"]))


_STARTS = ((1e-3, 1e-3), (1e-2, 1e-4), (1e-4, 1e-2), (5e-3, 5e-3))


def fit_rg(case: Case, prior: Optional[Dict[str, Tuple[float, float]]] = None, rate_bounds: Tuple[float, float] = RATE_BOUNDS,
           size_bound: float = 400.0, measurement_sd: float = MEASUREMENT_SD) -> Dict[str, float]:
    """Least squares in y. With a prior, data residuals are divided by measurement_sd and (log θ − μ)/σ is added."""
    d_first = float(np.expm1(case.y_hist[0]))
    lb = np.array([0.5, rate_bounds[0], rate_bounds[0]])
    ub = np.array([size_bound, rate_bounds[1], rate_bounds[1]])

    def residuals(x):
        data = case.y_hist - np.log1p(rg_diameter(case.t_hist, x[0], x[1], x[2]))
        if prior is None:
            return data
        pull = [(np.log(x[1]) - prior["k"][0]) / prior["k"][1], (np.log(x[2]) - prior["g"][0]) / prior["g"][1]]
        return np.concatenate([data / measurement_sd, pull])

    starts = [tuple(float(np.clip(v, *rate_bounds)) for v in pair) for pair in _STARTS]
    if prior is not None:
        starts.insert(0, (float(np.exp(prior["k"][0])), float(np.exp(prior["g"][0]))))
    best, best_loss = None, float("inf")
    for k0, g0 in starts:
        x0 = np.clip(np.array([max(1.0, d_first), k0, g0]), lb + 1e-12, ub - 1e-12)
        res = least_squares(residuals, x0, bounds=(lb, ub), x_scale=np.array([max(1.0, d_first), 1e-3, 1e-3]), max_nfev=200)
        loss = float(np.sum(res.fun ** 2))
        if loss < best_loss:
            best, best_loss = res, loss
    return {"d0": float(best.x[0]), "k": float(best.x[1]), "g": float(best.x[2])}


def population_prior(fits: Sequence[Dict[str, float]]) -> Dict[str, Tuple[float, float]]:
    out = {}
    for name in ("k", "g"):
        logs = np.log([f[name] for f in fits])
        out[name] = (float(np.mean(logs)), float(max(np.std(logs), 1e-3)))
    return out


# ---------------------------------------------------------------------------------------------------------------
# The learned correction
# ---------------------------------------------------------------------------------------------------------------

GRID = np.arange(0.0, HORIZON_DAYS + STEP_DAYS, STEP_DAYS)   # days since the third measurement


class Correction(torch.nn.Module):
    def __init__(self, use_arm: bool = True, n_categories: int = len(ARMS)):
        super().__init__()
        self.use_arm = use_arm
        n_in = BASE_FEATURES + (n_categories if use_arm else 0)
        self.net = torch.nn.Sequential(torch.nn.Linear(n_in, 32), torch.nn.Tanh(), torch.nn.Linear(32, 32), torch.nn.Tanh(),
                                       torch.nn.Linear(32, 1), torch.nn.Tanh())

    def forward(self, z):
        return self.net(z).squeeze(-1)


class Batch:
    """
    Cases and their base-curve fits, laid out on a grid from each patient's third measurement (7-day steps by
    default). A case's arm may name several categories separated by "|"; each must be in the vocabulary.
    """

    def __init__(self, cases: Sequence[Case], fits: Sequence[Dict[str, float]], use_arm: bool = True,
                 vocabulary: Sequence[str] = ARMS, grid: np.ndarray = None, bound: float = CORRECTION_BOUND,
                 weights: Optional[Sequence[float]] = None):
        self.cases = list(cases)
        w = np.ones(len(self.cases)) if weights is None else np.asarray(weights, dtype=float)
        self.weights = torch.tensor(w / w.sum(), dtype=torch.float32)       # each case's share of the loss
        self.grid = GRID if grid is None else np.asarray(grid, dtype=float)
        self.bound = bound
        GRID_ = self.grid
        n = len(self.cases)
        t3 = np.array([c.t_hist[-1] for c in self.cases])
        base = np.stack([rg_y(t3[i] + GRID_, fits[i]) for i in range(n)])
        self.base_steps = torch.tensor(np.diff(base, axis=1), dtype=torch.float32)          # exact change per step
        self.y3 = torch.tensor([c.y_hist[-1] for c in self.cases], dtype=torch.float32)
        static = np.array([[c.y_hist[-1] - c.y_hist[0], se_line(c)[0] * 100.0, (np.log(f["k"]) + 7.0) / 3.0,
                            (np.log(f["g"]) + 7.0) / 3.0, (c.first_day + c.t_hist[-1]) / 100.0]
                           for c, f in zip(self.cases, fits)])
        if use_arm:
            vocabulary = list(vocabulary)
            onehot = np.zeros((n, len(vocabulary)))
            for i, c in enumerate(self.cases):
                for label in c.arm.split("|"):
                    onehot[i, vocabulary.index(label)] = 1.0
            static = np.concatenate([static, onehot], axis=1)
        self.static = torch.tensor(static, dtype=torch.float32)
        m = max(len(c.t_fore) for c in self.cases)
        pos = np.zeros((n, m))
        mask = np.zeros((n, m))
        target = np.zeros((n, m))
        for i, c in enumerate(self.cases):
            k = len(c.t_fore)
            pos[i, :k] = np.clip((c.t_fore - t3[i]) / (GRID_[1] - GRID_[0]), 0.0, len(GRID_) - 1.0)
            mask[i, :k], target[i, :k] = 1.0, c.y_fore
        lo = np.minimum(np.floor(pos), len(GRID_) - 2).astype(int)
        self.lo = torch.tensor(lo, dtype=torch.long)
        self.frac = torch.tensor(pos - lo, dtype=torch.float32)
        self.mask = torch.tensor(mask, dtype=torch.float32)
        self.target = torch.tensor(target, dtype=torch.float32)

    def trajectory(self, model: Optional[Correction]) -> torch.Tensor:
        y, out = self.y3, [self.y3]
        step_days = float(self.grid[1] - self.grid[0])
        for step in range(len(self.grid) - 1):
            change = self.base_steps[:, step]
            if model is not None:
                time = torch.full_like(y, float(self.grid[step]) / 365.0)
                z = torch.cat([torch.stack([y / 5.0, time], dim=1), self.static], dim=1)
                change = change + step_days * self.bound * model(z)
            y = torch.clamp(y + change, min=0.0)
            out.append(y)
        return torch.stack(out, dim=1)

    def forecasts(self, model: Optional[Correction]) -> torch.Tensor:
        """Forecasts at each case's forecast times, by linear interpolation on the grid (padded with zeros)."""
        traj = self.trajectory(model)
        a = torch.gather(traj, 1, self.lo)
        b = torch.gather(traj, 1, self.lo + 1)
        return a + self.frac * (b - a)

    def loss(self, model: Optional[Correction]) -> torch.Tensor:
        err = (self.forecasts(model) - self.target) ** 2 * self.mask
        return ((err.sum(dim=1) / self.mask.sum(dim=1)) * self.weights).sum()

    def mean_rmse(self, model: Optional[Correction]) -> float:
        with torch.no_grad():
            err = (self.forecasts(model) - self.target) ** 2 * self.mask
            return float((torch.sqrt(err.sum(dim=1) / self.mask.sum(dim=1)) * self.weights).sum())

    def unpack(self, forecasts: torch.Tensor) -> List[np.ndarray]:
        arr = forecasts.detach().numpy()
        return [arr[i, :len(c.t_fore)].astype(float) for i, c in enumerate(self.cases)]


def anchored_base_forecasts(cases: Sequence[Case], fits: Sequence[Dict[str, float]]) -> List[np.ndarray]:
    """The base curve shifted to start at the third measurement, computed directly (not on the grid)."""
    out = []
    for c, f in zip(cases, fits):
        out.append(np.maximum(0.0, c.y_hist[-1] + rg_y(c.t_fore, f) - rg_y(c.t_hist[-1:], f)))
    return out


def train_correction(train: Batch, stop: Batch, seed: int, use_arm: bool = True, max_epochs: int = 300, patience: int = 30,
                     log=None, n_categories: int = len(ARMS)) -> Tuple[Correction, List[Dict[str, float]]]:
    torch.manual_seed(seed)
    model = Correction(use_arm=use_arm, n_categories=n_categories)
    opt = torch.optim.Adam(model.parameters(), lr=3e-3, weight_decay=1e-4)
    best_state, best_val, since, history = None, float("inf"), 0, []
    for epoch in range(1, max_epochs + 1):
        opt.zero_grad()
        loss = train.loss(model)
        loss.backward()
        opt.step()
        val = stop.mean_rmse(model)
        history.append({"epoch": epoch, "train_mse": float(loss.detach()), "stop_rmse": val})
        if log and epoch % 25 == 0:
            log(f"seed {seed} epoch {epoch}: train MSE {float(loss):.4f}, early-stopping RMSE {val:.4f}")
        if val < best_val - 1e-5:
            best_val, since = val, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            since += 1
            if since >= patience:
                break
    model.load_state_dict(best_state)
    return model, history


def ensemble_forecasts(models: Sequence[Correction], batch: Batch) -> List[np.ndarray]:
    with torch.no_grad():
        mean = torch.stack([batch.forecasts(m) for m in models]).mean(dim=0)
    return batch.unpack(mean)


# ---------------------------------------------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------------------------------------------

def rmse(case: Case, forecast: np.ndarray) -> float:
    return float(np.sqrt(np.mean((np.asarray(forecast) - case.y_fore) ** 2)))


def mae_mm(case: Case, forecast: np.ndarray) -> float:
    return float(np.mean(np.abs(to_mm(forecast) - to_mm(case.y_fore))))


def stack(model: np.ndarray, baseline: np.ndarray, w: float) -> np.ndarray:
    return w * np.asarray(model) + (1.0 - w) * np.asarray(baseline)


def best_stack_weight(cases: Sequence[Case], model: Sequence[np.ndarray], baseline: Sequence[np.ndarray]) -> Tuple[float, float]:
    scored = [(float(np.mean([rmse(c, stack(m, b, w)) for c, m, b in zip(cases, model, baseline)])), w) for w in STACK_GRID]
    best = min(scored)
    return best[1], best[0]
