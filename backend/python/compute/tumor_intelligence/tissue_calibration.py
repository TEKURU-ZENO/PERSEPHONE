"""
backend/python/compute/tumor_intelligence/tissue_calibration.py

Tumor vs normal models trained on the GDC pipeline, with thresholds calibrated on outside data. The design is
fixed in research/preregistration/tumor_normal_v2.md. Test cohorts are read only by scripts/validate_tissue_models.py.
"""

from __future__ import annotations

import datetime
import hashlib
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import joblib
import numpy as np

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS
from backend.python.compute.tumor_intelligence.cancer_trainer import (
    MIN_NORMALS,
    NORMAL_TISSUE_CODE,
    OUTER_FOLDS,
    TRANSCRIPTOME_PCS,
    _fit_tissue_model,
    _group_folds,
)
from backend.python.compute.tumor_intelligence.cancer_typer import (
    LOG,
    NORMAL,
    RANK,
    RANK_SCALE,
    TCGA,
    TUMOR,
    load_cache,
    within_sample_ranks,
)
from backend.python.compute.tumor_intelligence.datasets import DATA_DIR
from backend.python.compute.tumor_intelligence.genomic_data import load_expression, patient_of, sample_type
from backend.python.compute.tumor_intelligence.malignancy_model import _call

TISSUE_DIR = DATA_DIR / "models" / "tumor_intelligence" / "tissue_v2"
TEST_METRICS_PATH = Path(__file__).resolve().parents[4] / "research" / "results" / "tumor_normal_v2_metrics.json"
SPLIT_SALT = "persephone-tissue-v2"
CALIBRATION_COHORT = "CPTAC-3"
TARGET_RATES = (0.99, 0.95, 0.90)
TRANSFORMS = (LOG, RANK)
HOLDOUT_PERCENT = 20
MIN_CALIBRATION_SAMPLES = 10
TUMOR_CHECK_MINIMUM = 0.90

Progress = Optional[Callable[[str], None]]


def hash_percent(patient: str) -> int:
    return hashlib.sha256(f"{SPLIT_SALT}|{patient}".encode("utf-8")).digest()[0] * 100 // 256


def is_calibration_patient(patient: str) -> bool:
    """CPTAC-3 patients in the half that may set thresholds. The other half only scores them."""
    return hash_percent(patient) < 50


def is_selection_holdout(patient: str) -> bool:
    return hash_percent(patient) < HOLDOUT_PERCENT


def thresholds_at(y: np.ndarray, p: np.ndarray, rate: float) -> Dict[str, float]:
    """The same rule as the current models, at a chosen rate: below catches `rate` of tumors, above excludes `rate` of normals."""
    tumors = np.sort(p[y == 1])
    normals = np.sort(p[y == 0])
    below = float(tumors[int(np.floor((1 - rate) * len(tumors)))])
    above = float(normals[len(normals) - 1 - int(np.floor((1 - rate) * len(normals)))])
    if below > above:
        below = above = 0.5 * (below + above)
    return {"benign_below": below, "malignant_above": above}


def balanced_call_rate(y: np.ndarray, p: np.ndarray, thresholds: Dict[str, float]) -> Dict[str, float]:
    """An indeterminate call is not a correct call."""
    calls = _call(p, thresholds)
    tumor = float(np.mean(calls[y == 1] == "MALIGNANT"))
    normal = float(np.mean(calls[y == 0] == "BENIGN"))
    return {"tumors_called_tumor": tumor, "normals_called_normal": normal, "balanced": (tumor + normal) / 2}


def features_for(values: np.ndarray, transform: str) -> np.ndarray:
    """Log values, or ranks within the sample, for a samples by genes matrix."""
    return within_sample_ranks(values) if transform == RANK else np.nan_to_num(values, nan=0.0).astype(np.float32)


def _from_cache(matrix: np.ndarray, rows: np.ndarray, transform: str) -> np.ndarray:
    picked = np.asarray(matrix[rows], dtype=np.float32)
    return picked / RANK_SCALE if transform == RANK else picked


def fit_and_score(X: np.ndarray, y: np.ndarray, seed: int) -> Tuple[object, object]:
    return _fit_tissue_model(X, y, np.arange(X.shape[1]), TRANSCRIPTOME_PCS, seed)


def probability(fitted: Tuple[object, object], X: np.ndarray) -> np.ndarray:
    genome, model = fitted
    return model.predict_proba(genome.transform(X))[:, 1]


def out_of_fold(X: np.ndarray, y: np.ndarray, groups: np.ndarray, seed: int) -> np.ndarray:
    folds = _group_folds(y, groups, OUTER_FOLDS, seed)
    output = np.full(len(y), np.nan)
    for fold in range(OUTER_FOLDS):
        train, test = np.where(folds != fold)[0], np.where(folds == fold)[0]
        if len(test) and np.bincount(y[train], minlength=2).min() >= 2:
            output[test] = probability(fit_and_score(X[train], y[train], seed), X[test])
    return output


def eligible_cancers(labels: np.ndarray, cohorts: np.ndarray, tissues: np.ndarray) -> List[str]:
    return [c for c in sorted(CANCERS) if int(((labels == c) & (cohorts == TCGA) & (tissues == NORMAL)).sum()) >= MIN_NORMALS]


def rsem_holdout(code: str, genes: List[str]) -> Tuple[np.ndarray, np.ndarray]:
    """The held-out patients of one cancer, in the older RSEM pipeline, for standing in for a pipeline change."""
    expression = load_expression(code)
    position = {gene: i for i, gene in enumerate(expression.genes)}
    columns = [position.get(g, -1) for g in genes]
    rows, y = [], []
    for index, barcode in enumerate(expression.samples):
        kind = sample_type(barcode)
        if not is_selection_holdout(patient_of(barcode)) or kind not in ("01", "03", "06", NORMAL_TISSUE_CODE):
            continue
        rows.append(index)
        y.append(0 if kind == NORMAL_TISSUE_CODE else 1)
    values = expression.values[rows]
    picked = np.zeros((len(rows), len(genes)), dtype=np.float32)
    for target, column in enumerate(columns):
        if column >= 0:
            picked[:, target] = values[:, column]
    return picked, np.array(y)


def train_tissue_models(seed: int = 42, progress: Progress = None, directory: Path = TISSUE_DIR) -> Dict:
    log_matrix, rank_matrix, meta = load_cache()
    matrices = {LOG: log_matrix, RANK: rank_matrix}
    labels = np.array(meta["labels"])
    cohorts = np.array(meta["cohorts"])
    tissues = np.array(meta["tissues"])
    patients = np.array(meta["patients"])
    tissue_y = (tissues == TUMOR).astype(int)
    calibration_half = np.array([is_calibration_patient(p) for p in patients])
    holdout = np.array([is_selection_holdout(p) for p in patients])
    cancers = eligible_cancers(labels, cohorts, tissues)

    entries: Dict[Tuple[str, float], List[float]] = {(t, r): [] for t in TRANSFORMS for r in TARGET_RATES}
    for code in cancers:
        if progress:
            progress(f"Selection: {code}")
        tcga = np.where((labels == code) & (cohorts == TCGA) & ~holdout)[0]
        outside = np.where((labels == code) & (cohorts == CALIBRATION_COHORT) & calibration_half)[0]
        has_outside = (tissue_y[outside] == 0).sum() >= MIN_CALIBRATION_SAMPLES and (tissue_y[outside] == 1).sum() >= MIN_CALIBRATION_SAMPLES
        rsem_values, rsem_y = rsem_holdout(code, meta["genes"])
        has_rsem = (rsem_y == 0).sum() >= 2 and (rsem_y == 1).sum() >= 2
        for transform in TRANSFORMS:
            X = _from_cache(matrices[transform], tcga, transform)
            y = tissue_y[tcga]
            oof = out_of_fold(X, y, patients[tcga], seed)
            scored = ~np.isnan(oof)
            fitted = fit_and_score(X, y, seed)
            rsem_p = probability(fitted, features_for(rsem_values, transform)) if has_rsem else None
            outside_p = probability(fitted, _from_cache(matrices[transform], outside, transform)) if has_outside else None
            for rate in TARGET_RATES:
                limits = thresholds_at(y[scored], oof[scored], rate)
                if has_rsem:
                    entries[(transform, rate)].append(balanced_call_rate(rsem_y, rsem_p, limits)["balanced"])
                if has_outside:
                    entries[(transform, rate)].append(balanced_call_rate(tissue_y[outside], outside_p, limits)["balanced"])
    scores = {f"{t}_{r}": float(np.mean(v)) for (t, r), v in entries.items()}
    transform, rate = max(entries, key=lambda key: np.mean(entries[key]))

    models: Dict[str, Dict] = {}
    matrix = matrices[transform]
    for code in cancers:
        if progress:
            progress(f"Final fit: {code}")
        rows = np.where((labels == code) & (cohorts == TCGA))[0]
        X = _from_cache(matrix, rows, transform)
        y = tissue_y[rows]
        oof = out_of_fold(X, y, patients[rows], seed)
        scored = ~np.isnan(oof)
        fitted = fit_and_score(X, y, seed)
        limits = thresholds_at(y[scored], oof[scored], rate)
        source = "TCGA, within training"
        outside = np.where((labels == code) & (cohorts == CALIBRATION_COHORT) & calibration_half)[0]
        if (tissue_y[outside] == 0).sum() >= MIN_CALIBRATION_SAMPLES and (tissue_y[outside] == 1).sum() >= MIN_CALIBRATION_SAMPLES:
            limits = thresholds_at(tissue_y[outside], probability(fitted, _from_cache(matrix, outside, transform)), rate)
            source = "CPTAC-3 calibration half"
        models[code] = {"genome": fitted[0], "model": fitted[1], "thresholds": limits, "threshold_source": source,
                        "n_tumor": int((y == 1).sum()), "n_normal": int((y == 0).sum())}

    artifact = {
        "trained_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "seed": seed, "genes": meta["genes"],
        "transform": transform, "rate": rate, "selection_scores": scores, "cancers": cancers, "models": models,
    }
    directory.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, directory / "tissue_models.joblib", compress=3)
    return artifact


def score_expression(artifact: Dict, code: str, expression: Dict[str, float]) -> Tuple[float, str, float]:
    """
    One sample as {gene: value}. Returns probability, call and the share of genes measured. Ranks are taken among
    measured genes, and a missing gene takes its training mean, which adds no signal, as the other models do.
    """
    entry = artifact["models"][code]
    genes = artifact["genes"]
    known = np.array([gene in expression for gene in genes])
    vector = entry["genome"].mean.astype(np.float32).copy()
    if known.any():
        measured = np.array([float(expression[g]) for g, k in zip(genes, known) if k], dtype=np.float32)
        vector[known] = within_sample_ranks(measured[None, :])[0] if artifact["transform"] == RANK else measured
    p = float(probability((entry["genome"], entry["model"]), vector[None, :])[0])
    return p, str(_call(np.array([p]), entry["thresholds"])[0]), float(known.mean())


def validation_status(code: str, metrics: Optional[Dict]) -> Dict:
    """What the one outside test showed for this cancer, in terms a reader can act on."""
    if not metrics:
        return {"status": "not_tested", "summary": "This model has no outside test on record."}
    def rows(section: str) -> List[Tuple[str, Dict]]:
        return [(label, row["new"]) for label, row in metrics[section].items() if label == code or label.startswith(f"{code} (")]

    full = rows("fresh") + rows("held_out")
    tumors_only = rows("tumor_only")
    weak = [(label, row) for label, row in tumors_only if row["tumors_called_tumor"] < TUMOR_CHECK_MINIMUM]
    if weak:
        label, row = weak[0]
        return {
            "status": "not_validated",
            "summary": f"Failed an outside test: {row['tumors_called_tumor'] * 100:.1f}% of tumors called tumor in {label}.",
            "warning": f"In {label}, {row['tumors_called_normal'] * 100:.1f}% of tumors were called normal tissue. A normal tissue call for this cancer is not reassurance.",
        }
    if any(not row["meets_criteria"] for _, row in full):
        label, row = next((l, r) for l, r in full if not r["meets_criteria"])
        return {
            "status": "below_criteria",
            "summary": f"Below the criteria in {label}: {row['tumors_called_tumor'] * 100:.1f}% of tumors called tumor, {row['normals_called_normal'] * 100:.1f}% of normals called normal.",
            "warning": "This model did not meet the outside test criteria, so read this call with caution.",
        }
    if full:
        tested = ", ".join(label for label, _ in full)
        return {"status": "met_criteria", "summary": f"Met the outside test criteria in {tested}. These are research cohorts, reviewed by no clinician."}
    if tumors_only:
        label, row = tumors_only[0]
        return {
            "status": "tumors_only",
            "summary": f"Tested on tumors only, in {label}: {row['tumors_called_tumor'] * 100:.1f}% called tumor.",
            "warning": "No outside test included normal tissue for this cancer, so false tumor calls are unmeasured.",
        }
    return {"status": "not_tested", "summary": "This cancer has no outside test.",
            "warning": "No outside cohort has tested this model, so its thresholds may not carry over to your data."}


def score_samples(artifact: Dict, code: str, values: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Probabilities and calls for samples by the artifact's genes, in log2 scale."""
    entry = artifact["models"][code]
    p = probability((entry["genome"], entry["model"]), features_for(values, artifact["transform"]))
    return p, _call(p, entry["thresholds"])
