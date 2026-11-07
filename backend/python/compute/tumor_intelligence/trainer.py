"""
backend/python/compute/tumor_intelligence/trainer.py

Fetches data, trains both models and evaluates them on patients held out from training.
Artifacts go to the git-ignored data/models folder and are rebuilt on any machine that lacks them.
"""

from __future__ import annotations

import datetime
import json
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import joblib
import numpy as np
import sklearn
from scipy.stats import wilcoxon
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import KFold

from backend.python.compute.clinical_validation.calibration.ias_loader import load_all_ias_patients
from backend.python.compute.tumor_intelligence.datasets import (
    DATA_DIR,
    ROOT_DIR,
    WDBC,
    WDBC_FEATURES,
    ensure_ias_dataset,
    load_ias_relapse_labels,
    load_wdbc,
)
from backend.python.compute.tumor_intelligence.intensity_model import (
    HORIZON_BINS,
    PatientSeries,
    calibrate_intervals,
    cumulative_on_days,
    fit_patient,
    fit_population,
    floor_now,
    forecast_errors,
    horizon_bin,
    rollout,
    select_lag,
)
from backend.python.compute.tumor_intelligence.malignancy_model import bootstrap_ci, train_malignancy_model

MODEL_DIR = DATA_DIR / "models" / "tumor_intelligence"
INTENSITY_ARTIFACT = MODEL_DIR / "intensity_v1.json"
MALIGNANCY_ARTIFACT = MODEL_DIR / "malignancy_v1.joblib"
MIN_CYCLE1_VISITS = 4
ROLLING_MIN_VISITS = 4
ROLLING_STRIDE = 3
SIX_MONTH_MIN_DAYS = 150.0
SIX_MONTH_MAX_DAYS = 210.0

Progress = Optional[Callable[[str], None]]


def _say(progress: Progress, message: str) -> None:
    if progress:
        progress(message)


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT_DIR), capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        return "UNKNOWN_COMMIT"


def load_ias_cohort(data_dir: Optional[Path] = None) -> List[PatientSeries]:
    cohort = []
    for patient in load_all_ias_patients(data_dir):
        visits = patient.measurements
        cohort.append(PatientSeries(
            patient_id=patient.filepath.stem.replace("patient", ""),
            cohort=patient.cohort,
            days=np.array([v.elapsed_days for v in visits], dtype=float),
            psa=np.array([v.psa if v.psa is not None and v.psa >= 0.0 else np.nan for v in visits], dtype=float),
            on_treatment=np.array([v.treatment_status for v in visits], dtype=int),
            cycle=np.array([v.cycle for v in visits], dtype=int),
        ))
    return [s for s in cohort if s.observed.sum() >= 2]


def _binned(errors: Sequence[Tuple[float, float]]) -> List[List[float]]:
    bins: List[List[float]] = [[] for _ in HORIZON_BINS]
    for days_ahead, err in errors:
        bins[horizon_bin(days_ahead)].append(abs(err))
    return bins


def _merge_bins(target: List[List[float]], extra: List[List[float]]) -> None:
    for into, values in zip(target, extra):
        into.extend(values)


def _rolling_errors(series: PatientSeries, prior) -> Dict[str, List[Tuple[float, float]]]:
    """
    Tracking test: at every third visit, refit on the visits so far only, then forecast the next visit
    and the visit about six months ahead. Paired with a last-observation forecast.
    """
    observed = np.where(series.observed)[0]
    out: Dict[str, List[Tuple[float, float]]] = {"next_visit": [], "six_month": []}
    theta = None
    for position in range(ROLLING_MIN_VISITS - 1, len(observed) - 1, ROLLING_STRIDE):
        now = int(observed[position])
        history = np.zeros(len(series.days), dtype=bool)
        history[: now + 1] = True
        theta, _ = fit_patient(series.truncated(history), prior, theta)
        pred = rollout(theta, series, prior.lag_days, start=now)
        y_now = series.log_psa[now]
        nxt = int(observed[position + 1])
        out["next_visit"].append((abs(series.log_psa[nxt] - pred[nxt]), abs(series.log_psa[nxt] - y_now)))
        ahead = series.days[observed[position + 1:]] - series.days[now]
        window = observed[position + 1:][(ahead >= SIX_MONTH_MIN_DAYS) & (ahead <= SIX_MONTH_MAX_DAYS)]
        if len(window):
            far = int(window[0])
            out["six_month"].append((abs(series.log_psa[far] - pred[far]), abs(series.log_psa[far] - y_now)))
    return out


def _summarize_paired(pairs: Sequence[Tuple[float, float]]) -> Dict:
    arr = np.array(pairs, dtype=float)
    return {
        "n_forecasts": int(len(arr)),
        "model_rmse": float(np.sqrt(np.mean(arr[:, 0] ** 2))),
        "last_observation_rmse": float(np.sqrt(np.mean(arr[:, 1] ** 2))),
        "model_median_abs_error": float(np.median(arr[:, 0])),
        "last_observation_median_abs_error": float(np.median(arr[:, 1])),
    }


def evaluate_intensity(cohort: List[PatientSeries], relapse: Dict[str, Dict[str, bool]], seed: int = 42,
                       n_folds: int = 5, progress: Progress = None) -> Dict:
    """Patient-level cross-validation: a test patient contributes nothing to the population model."""
    per_patient: Dict[str, Dict] = {}
    oof_bins: List[List[float]] = [[] for _ in HORIZON_BINS]
    covered = {"80": [], "95": []}
    rolling = {"next_visit": [], "six_month": []}
    relapse_rows: List[Tuple[bool, float, float]] = []
    lags: List[float] = []

    splitter = KFold(n_folds, shuffle=True, random_state=seed)
    for fold, (train_idx, test_idx) in enumerate(splitter.split(cohort)):
        _say(progress, f"Intensity cross-validation: fold {fold + 1}/{n_folds}")
        train = [cohort[i] for i in train_idx]
        lag = select_lag(train)
        lags.append(lag)

        # Interval widths come from training patients left out of this inner population fit.
        rng = np.random.default_rng(seed + fold)
        order = rng.permutation(len(train))
        n_cal = max(5, len(train) // 4)
        calibration, proper = [train[i] for i in order[:n_cal]], [train[i] for i in order[n_cal:]]
        inner_prior, _ = fit_population(proper, lag, n_iter=3)
        cal_bins: List[List[float]] = [[] for _ in HORIZON_BINS]
        for series in calibration:
            c1 = series.truncated(series.cycle == 1)
            if c1.observed.sum() >= MIN_CYCLE1_VISITS:
                theta, _ = fit_patient(c1, inner_prior)
                _merge_bins(cal_bins, _binned(forecast_errors(series, theta, lag)))
        widths = calibrate_intervals(cal_bins)

        prior, _ = fit_population(train, lag)
        for i in test_idx:
            series = cohort[i]
            c1 = series.truncated(series.cycle == 1)
            if c1.observed.sum() < MIN_CYCLE1_VISITS:
                continue
            theta, _ = fit_patient(c1, prior)
            errors = forecast_errors(series, theta, lag)
            if errors:
                key = f"{series.cohort}/{series.patient_id}"
                per_patient[key] = {"log_psa_rmse": float(np.sqrt(np.mean([e ** 2 for _, e in errors]))),
                                    "n_scored": len(errors)}
                _merge_bins(oof_bins, _binned(errors))
                for days_ahead, err in errors:
                    bin_idx = horizon_bin(days_ahead)
                    for level in covered:
                        covered[level].append(abs(err) <= widths[level][bin_idx])
            label = relapse.get(series.cohort, {}).get(series.patient_id)
            if label is not None:
                c1_values = c1.psa[c1.observed]
                relapse_rows.append((label, floor_now(theta, cumulative_on_days(c1)), float(np.min(c1_values))))
            result = _rolling_errors(series, prior)
            for key_name in rolling:
                rolling[key_name].extend(result[key_name])

    y = np.array([r[0] for r in relapse_rows], dtype=int)
    floor_scores = np.array([r[1] for r in relapse_rows], dtype=float)
    nadir_scores = np.array([r[2] for r in relapse_rows], dtype=float)
    rmse = [v["log_psa_rmse"] for v in per_patient.values()]
    return {
        "per_patient": per_patient,
        "cycle2_forecast": {
            "n_patients": len(rmse),
            "median_log_psa_rmse": float(np.median(rmse)),
            "iqr_log_psa_rmse": [float(np.percentile(rmse, 25)), float(np.percentile(rmse, 75))],
        },
        "interval_coverage": {f"nominal_{k}": float(np.mean(v)) for k, v in covered.items()},
        "tracking": {name: _summarize_paired(pairs) for name, pairs in rolling.items()},
        "relapse_discrimination": {
            "n_patients": int(len(y)),
            "n_relapsed": int(y.sum()),
            "intensity_floor_auroc": float(roc_auc_score(y, floor_scores)),
            "intensity_floor_auroc_ci95": bootstrap_ci(y, floor_scores, roc_auc_score, seed),
            "cycle1_nadir_auroc": float(roc_auc_score(y, nadir_scores)),
            "cycle1_nadir_auroc_ci95": bootstrap_ci(y, nadir_scores, roc_auc_score, seed),
        },
        "fold_selected_lag_days": lags,
        "oof_error_bins": oof_bins,
    }


def compare_to_baseline(per_patient: Dict[str, Dict], baseline: Dict[str, float]) -> Dict:
    """Paired comparison on patients scored by both models."""
    keys = sorted(set(per_patient) & set(baseline))
    ours = np.array([per_patient[k]["log_psa_rmse"] for k in keys])
    other = np.array([baseline[k] for k in keys])
    return {
        "n_patients": len(keys),
        "median_rmse_this_model": float(np.median(ours)),
        "median_rmse_baseline": float(np.median(other)),
        "wins": int(np.sum(ours < other)),
        "wilcoxon_p_two_sided": float(wilcoxon(ours, other).pvalue),
    }


def train_intensity(seed: int = 42, progress: Progress = None, ias_dir: Optional[Path] = None) -> Dict:
    directory = ensure_ias_dataset(ias_dir)
    cohort = load_ias_cohort(directory)
    relapse = load_ias_relapse_labels(directory)
    evaluation = evaluate_intensity(cohort, relapse, seed=seed, progress=progress)

    _say(progress, "Intensity model: fitting the final population model on all patients")
    lag = select_lag(cohort)
    prior, thetas = fit_population(cohort, lag)

    artifact = {
        "model": "hierarchical_log_kinetic_v1",
        "indication": "prostate_ias",
        "biomarker": "PSA",
        "trained_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "seed": seed,
        "n_patients": len(cohort),
        "prior": prior.to_dict(),
        "interval_half_widths": calibrate_intervals(evaluation.pop("oof_error_bins")),
        "horizon_bins_days": [[lo, None if hi == float("inf") else hi] for lo, hi in HORIZON_BINS],
        # Each training patient's (f0, rho), so a floor is ranked against others at the same exposure.
        "floor_reference": [[float(t[0]), float(t[4])] for t in thetas],
        "evaluation": evaluation,
    }
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    INTENSITY_ARTIFACT.write_text(json.dumps(artifact, indent=1), encoding="utf-8")
    return artifact


def train_malignancy(seed: int = 42, progress: Progress = None) -> Dict:
    _say(progress, "Malignancy model: fetching data and training")
    X, y = load_wdbc()
    artifact = train_malignancy_model(X, y, WDBC_FEATURES, seed=seed)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"artifact": artifact, "sklearn_version": sklearn.__version__, "dataset_sha256": WDBC.sha256,
                 "git_commit": git_commit(),
                 "trained_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}, MALIGNANCY_ARTIFACT)
    return artifact.metrics
