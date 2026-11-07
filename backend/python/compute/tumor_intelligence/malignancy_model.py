"""
backend/python/compute/tumor_intelligence/malignancy_model.py

Benign vs malignant classifier for breast masses described by fine-needle-aspirate nuclear features.

Scope is deliberately narrow: it is trained on one modality from one organ. It does not answer
"does this person have cancer", and inputs that do not resemble the training population are refused.

Three safeguards apply at prediction time:
  - probabilities checked for calibration, with recalibration only when it helps,
  - an INDETERMINATE band whose thresholds are set on out-of-fold training predictions,
  - an out-of-distribution check using Mahalanobis distance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.covariance import LedoitWolf
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import RepeatedStratifiedKFold, StratifiedKFold, cross_val_predict, train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

TARGET_SAFETY_RATE = 0.99
OOD_QUANTILE = 0.995


def candidate_models(seed: int) -> Dict:
    return {
        "logistic_regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=5000, C=1.0)),
        "rbf_svm": make_pipeline(StandardScaler(), SVC(C=3.0, gamma="scale", probability=True, random_state=seed)),
        "gradient_boosting": HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200,
                                                            random_state=seed),
    }


def _log_loss(y: np.ndarray, p: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def _expected_calibration_error(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    return float(sum(abs(y[idx == b].mean() - p[idx == b].mean()) * np.mean(idx == b)
                     for b in range(bins) if np.any(idx == b)))


def _safety_thresholds(y: np.ndarray, p: np.ndarray) -> Dict[str, float]:
    """
    benign_below: highest cut-off that still catches TARGET_SAFETY_RATE of malignancies.
    malignant_above: lowest cut-off at which TARGET_SAFETY_RATE of benign masses are excluded.
    """
    malignant = np.sort(p[y == 1])
    benign = np.sort(p[y == 0])
    missed_allowed = int(np.floor((1 - TARGET_SAFETY_RATE) * len(malignant)))
    false_allowed = int(np.floor((1 - TARGET_SAFETY_RATE) * len(benign)))
    benign_below = float(malignant[missed_allowed])
    malignant_above = float(benign[len(benign) - 1 - false_allowed])
    if benign_below > malignant_above:
        benign_below = malignant_above = 0.5 * (benign_below + malignant_above)
    return {"benign_below": benign_below, "malignant_above": malignant_above}


def bootstrap_ci(y: np.ndarray, p: np.ndarray, metric, seed: int, n_boot: int = 2000) -> List[float]:
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n_boot):
        idx = rng.integers(0, len(y), len(y))
        if 0 < y[idx].sum() < len(y):
            values.append(metric(y[idx], p[idx]))
    return [float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))]


def _call(p: np.ndarray, thresholds: Dict[str, float]) -> np.ndarray:
    out = np.full(len(p), "INDETERMINATE", dtype=object)
    out[p < thresholds["benign_below"]] = "BENIGN"
    out[p > thresholds["malignant_above"]] = "MALIGNANT"
    return out


@dataclass
class MalignancyArtifact:
    model_name: str
    model: object
    thresholds: Dict[str, float]
    feature_names: List[str]
    ood_location: np.ndarray
    ood_precision: np.ndarray
    ood_limit: float
    metrics: Dict
    # Locked-test rows only, so the dashboard can demonstrate on data the model never saw.
    holdout_examples: List[Dict]


def _mahalanobis(x: np.ndarray, location: np.ndarray, precision: np.ndarray) -> np.ndarray:
    delta = np.log1p(x) - location
    return np.sqrt(np.einsum("ij,jk,ik->i", delta, precision, delta))


def train_malignancy_model(X: np.ndarray, y: np.ndarray, feature_names: List[str], seed: int = 42,
                           n_repeats: int = 5) -> MalignancyArtifact:
    # The locked test set takes no part in model selection, calibration or threshold setting.
    X_dev, X_test, y_dev, y_test = train_test_split(X, y, test_size=0.2, stratify=y, random_state=seed)

    comparison = {}
    for name, estimator in candidate_models(seed).items():
        losses, aucs = [], []
        splitter = RepeatedStratifiedKFold(n_splits=5, n_repeats=n_repeats, random_state=seed)
        for train_idx, val_idx in splitter.split(X_dev, y_dev):
            estimator.fit(X_dev[train_idx], y_dev[train_idx])
            p = estimator.predict_proba(X_dev[val_idx])[:, 1]
            losses.append(_log_loss(y_dev[val_idx], p))
            aucs.append(roc_auc_score(y_dev[val_idx], p))
        comparison[name] = {"cv_log_loss": float(np.mean(losses)), "cv_auroc": float(np.mean(aucs))}
    best_name = min(comparison, key=lambda k: comparison[k]["cv_log_loss"])

    def build(use_calibration: bool):
        base = candidate_models(seed)[best_name]
        return CalibratedClassifierCV(base, method="sigmoid", cv=5) if use_calibration else base

    # Recalibration is kept only if it improves out-of-fold log loss on development data.
    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    oof_raw = cross_val_predict(build(False), X_dev, y_dev, cv=folds, method="predict_proba")[:, 1]
    oof_cal = cross_val_predict(build(True), X_dev, y_dev, cv=folds, method="predict_proba")[:, 1]
    use_calibration = _log_loss(y_dev, oof_cal) < _log_loss(y_dev, oof_raw)
    oof = oof_cal if use_calibration else oof_raw
    thresholds = _safety_thresholds(y_dev, oof)

    model = build(use_calibration).fit(X_dev, y_dev)
    p_test = model.predict_proba(X_test)[:, 1]
    calls = _call(p_test, thresholds)
    decided = calls != "INDETERMINATE"
    called_malignant = calls == "MALIGNANT"

    # Baseline scored on the same locked test set.
    baseline = candidate_models(seed)["logistic_regression"].fit(X_dev, y_dev)
    p_base = baseline.predict_proba(X_test)[:, 1]

    log_dev = np.log1p(X_dev)
    shrunk = LedoitWolf().fit(log_dev)
    location, precision = shrunk.location_, shrunk.precision_
    ood_limit = float(np.quantile(_mahalanobis(X_dev, location, precision), OOD_QUANTILE))

    tp = int(np.sum(decided & called_malignant & (y_test == 1)))
    fn = int(np.sum(decided & ~called_malignant & (y_test == 1)))
    tn = int(np.sum(decided & ~called_malignant & (y_test == 0)))
    fp = int(np.sum(decided & called_malignant & (y_test == 0)))
    metrics = {
        "n_development": int(len(y_dev)),
        "n_locked_test": int(len(y_test)),
        "n_locked_test_malignant": int(y_test.sum()),
        "selected_model": best_name,
        "recalibrated": bool(use_calibration),
        "model_comparison_cv": comparison,
        "locked_test": {
            "auroc": float(roc_auc_score(y_test, p_test)),
            "auroc_ci95": bootstrap_ci(y_test, p_test, roc_auc_score, seed),
            "brier": float(brier_score_loss(y_test, p_test)),
            "ece": _expected_calibration_error(y_test, p_test),
            "baseline_logistic_auroc": float(roc_auc_score(y_test, p_base)),
            "baseline_logistic_brier": float(brier_score_loss(y_test, p_base)),
            "decided_fraction": float(decided.mean()),
            "indeterminate_count": int((~decided).sum()),
            "true_positive": tp, "false_negative": fn, "true_negative": tn, "false_positive": fp,
            "sensitivity_when_decided": tp / (tp + fn) if tp + fn else None,
            "specificity_when_decided": tn / (tn + fp) if tn + fp else None,
        },
        "thresholds": thresholds,
    }

    rng = np.random.default_rng(seed)
    holdout = []
    for label in (0, 1):
        for i in rng.choice(np.where(y_test == label)[0], size=min(3, int((y_test == label).sum())), replace=False):
            holdout.append({"features": dict(zip(feature_names, X_test[i].tolist())),
                            "true_label": "MALIGNANT" if label else "BENIGN"})

    return MalignancyArtifact(best_name, model, thresholds, feature_names, location, precision, ood_limit, metrics,
                              holdout)


def classify(artifact: MalignancyArtifact, features: Dict[str, float]) -> Dict:
    missing = [name for name in artifact.feature_names if name not in features]
    if missing:
        raise ValueError(f"Missing required features: {', '.join(missing)}")
    row = np.array([[float(features[name]) for name in artifact.feature_names]])
    if not np.all(np.isfinite(row)) or np.any(row < 0):
        raise ValueError("Features must be finite and non-negative.")

    distance = float(_mahalanobis(row, artifact.ood_location, artifact.ood_precision)[0])
    if distance > artifact.ood_limit:
        return {"call": "OUT_OF_SCOPE", "malignantProbability": None, "oodDistance": distance,
                "oodLimit": artifact.ood_limit,
                "reason": "Input is unlike the training population, so no probability is reported."}
    probability = float(artifact.model.predict_proba(row)[0, 1])
    call = str(_call(np.array([probability]), artifact.thresholds)[0])
    return {"call": call, "malignantProbability": probability, "oodDistance": distance,
            "oodLimit": artifact.ood_limit, "thresholds": artifact.thresholds}
