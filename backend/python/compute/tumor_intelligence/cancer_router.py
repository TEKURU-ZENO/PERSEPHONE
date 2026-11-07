"""
backend/python/compute/tumor_intelligence/cancer_router.py

Cancer type check across all 33 types. A specialist only answers for its own cancer, so a sample is
refused when this model finds its declared type implausible.
"""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS, get_cancer
from backend.python.compute.tumor_intelligence.cancer_models import GenomeMap
from backend.python.compute.tumor_intelligence.cancer_trainer import (
    NORMAL_TISSUE_CODE,
    OUTER_FOLDS,
    SPECIALIST_DIR,
    _group_folds,
    _select_primary_tumors,
    _site_is_usable,
)
from backend.python.compute.tumor_intelligence.genomic_data import load_expression, load_robust_genes, patient_of, sample_type, site_of

ROUTER_PCS = 100
# Fixed before evaluation: a declared type is plausible unless the model gives it under 5%.
GATE_MIN_PROBABILITY = 0.05
MAX_CONFUSIONS = 3

Progress = Optional[Callable[[str], None]]


def router_path(directory: Path = SPECIALIST_DIR) -> Path:
    return directory / "router.joblib"


def _fit(X: np.ndarray, y: np.ndarray, seed: int):
    genome = GenomeMap.fit(X, np.arange(X.shape[1]), ROUTER_PCS, seed)
    return genome, LogisticRegression(C=0.1, max_iter=1000).fit(genome.transform(X), y)


def router_metrics(probabilities: np.ndarray, y: np.ndarray, classes: List[str], schemes: Dict[str, str]) -> Dict:
    """Gate behaviour per cancer, including how often other cancers' samples would get through."""
    top = probabilities.argmax(axis=1)
    per_cancer = {}
    for index, code in enumerate(classes):
        own = y == index
        accepted = probabilities[:, index] >= GATE_MIN_PROBABILITY
        leaks = sorted(((classes[j], float(accepted[y == j].mean())) for j in range(len(classes)) if j != index and (y == j).any()),
                       key=lambda item: -item[1])[:MAX_CONFUSIONS]
        per_cancer[code] = {
            "n_samples": int(own.sum()), "validation_scheme": schemes[code],
            "recall": float((top[own] == index).mean()),
            "own_samples_refused": float((~accepted[own]).mean()),
            "other_cancers_accepted": float(accepted[~own].mean()),
            "most_accepted_other_cancers": [{"cancer": c, "rate": rate} for c, rate in leaks],
        }
    balanced = float(np.mean([per_cancer[c]["recall"] for c in classes]))
    return {"accuracy": float((top == y).mean()), "balanced_accuracy": balanced, "n_samples": int(len(y)),
            "gate_min_probability": GATE_MIN_PROBABILITY, "per_cancer": per_cancer}


def train_router(seed: int = 42, progress: Progress = None, directory: Path = SPECIALIST_DIR) -> Dict:
    matrices, labels, groups = [], [], []
    schemes: Dict[str, str] = {}
    classes = sorted(CANCERS)
    genes: Optional[List[str]] = None
    robust = load_robust_genes(directory)
    for index, code in enumerate(classes):
        if progress:
            progress(f"Cancer type check: loading {code}")
        expression = load_expression(code)
        rows = _select_primary_tumors(get_cancer(code), expression.samples) + [
            i for i, b in enumerate(expression.samples) if sample_type(b) == NORMAL_TISSUE_CODE]
        barcodes = [expression.samples[i] for i in rows]
        by_site = _site_is_usable(barcodes)
        schemes[code] = "held_out_sites" if by_site else "held_out_patients"
        groups += [site_of(b) if by_site else patient_of(b) for b in barcodes]
        if genes is None:
            genes = [g for g in expression.genes if robust is None or g in robust]
        position = {gene: i for i, gene in enumerate(expression.genes)}
        columns = [position[g] for g in genes if g in position]
        if len(columns) != len(genes):
            kept = set(expression.genes)
            keep_mask = [g in kept for g in genes]
            matrices = [m[:, keep_mask] for m in matrices]
            genes = [g for g in genes if g in kept]
            columns = [position[g] for g in genes]
        matrices.append(expression.values[rows][:, columns])
        labels += [index] * len(rows)
    X = np.vstack(matrices)
    del matrices
    y = np.array(labels)
    group_array = np.array(groups)

    folds = _group_folds(y, group_array, OUTER_FOLDS, seed)
    probabilities = np.zeros((len(y), len(classes)), dtype=np.float32)
    for fold in range(OUTER_FOLDS):
        if progress:
            progress(f"Cancer type check: validation fold {fold + 1} of {OUTER_FOLDS}")
        train, test = np.where(folds != fold)[0], np.where(folds == fold)[0]
        genome, model = _fit(X[train], y[train], seed)
        probabilities[np.ix_(test, model.classes_)] = model.predict_proba(genome.transform(X[test]))

    if progress:
        progress("Cancer type check: final fit")
    genome, model = _fit(X, y, seed)
    artifact = {
        "trained_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "seed": seed,
        "classes": classes, "genes": genes, "genome": genome,
        "coef": model.coef_.astype(np.float32), "intercept": model.intercept_.astype(np.float32),
        "metrics": router_metrics(probabilities, y, classes, schemes),
    }
    directory.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, router_path(directory), compress=3)
    return artifact


def type_probabilities(artifact: Dict, expression: Dict[str, float]) -> Dict[str, float]:
    """Genes not supplied take the training mean, because the callers have already checked coverage."""
    vector = artifact["genome"].mean.astype(float).copy()
    for index, gene in enumerate(artifact["genes"]):
        if gene in expression:
            vector[index] = float(expression[gene])
    scores = artifact["genome"].transform(vector[None, :]) @ artifact["coef"].T + artifact["intercept"]
    scores = scores[0] - scores.max()
    probabilities = np.exp(scores) / np.exp(scores).sum()
    return {code: float(p) for code, p in zip(artifact["classes"], probabilities)}
