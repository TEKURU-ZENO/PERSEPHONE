"""
backend/python/compute/tumor_intelligence/cancer_models.py

Model components shared by the per-cancer specialists: a ridge Cox model, gene-space principal
components, Harrell concordance and a check that a sample resembles the training tissue.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from sklearn.utils.extmath import randomized_svd

MIN_STD = 0.1
MAX_LINEAR_PREDICTOR = 30.0


def cox_fit(X: np.ndarray, time: np.ndarray, event: np.ndarray, penalty: np.ndarray, iterations: int = 30) -> np.ndarray:
    """Newton fit of a Cox model with Breslow ties and a per-coefficient ridge penalty."""
    order = np.argsort(-time, kind="stable")
    X, time, event = X[order], time[order], event[order].astype(bool)
    last_in_tie = np.searchsorted(-time, -time, side="right") - 1
    at_risk_end = last_in_tie[event]
    x_event_sum = X[event].sum(axis=0)
    beta = np.zeros(X.shape[1])

    def objective(b: np.ndarray) -> float:
        lp = np.clip(X @ b, -MAX_LINEAR_PREDICTOR, MAX_LINEAR_PREDICTOR)
        return float(lp[event].sum() - np.log(np.cumsum(np.exp(lp))[at_risk_end]).sum() - 0.5 * np.sum(penalty * b * b))

    current = objective(beta)
    for _ in range(iterations):
        weight = np.exp(np.clip(X @ beta, -MAX_LINEAR_PREDICTOR, MAX_LINEAR_PREDICTOR))
        s0 = np.cumsum(weight)[at_risk_end]
        s1 = np.cumsum(weight[:, None] * X, axis=0)[at_risk_end]
        s2 = np.cumsum(weight[:, None, None] * X[:, :, None] * X[:, None, :], axis=0)[at_risk_end]
        mean = s1 / s0[:, None]
        gradient = x_event_sum - mean.sum(axis=0) - penalty * beta
        hessian = (s2 / s0[:, None, None]).sum(axis=0) - mean.T @ mean + np.diag(penalty)
        step = np.linalg.solve(hessian + 1e-8 * np.eye(len(beta)), gradient)
        scale = 1.0
        while scale > 1e-4 and objective(beta + scale * step) < current:
            scale *= 0.5
        beta = beta + scale * step
        updated = objective(beta)
        if abs(updated - current) < 1e-7:
            break
        current = updated
    return beta


def cox_score_z(X: np.ndarray, time: np.ndarray, event: np.ndarray) -> np.ndarray:
    """Univariate Cox score-test z for every column, computed together for genome-wide screens."""
    order = np.argsort(-time, kind="stable")
    X, time, event = X[order].astype(np.float64), time[order], event[order].astype(bool)
    at_risk_end = (np.searchsorted(-time, -time, side="right") - 1)[event]
    s0 = (at_risk_end + 1.0)[:, None]
    mean = np.cumsum(X, axis=0)[at_risk_end] / s0
    second = np.cumsum(X * X, axis=0)[at_risk_end] / s0
    score = X[event].sum(axis=0) - mean.sum(axis=0)
    information = (second - mean * mean).sum(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(information > 1e-12, score / np.sqrt(information), 0.0)


def concordance_counts(time: np.ndarray, event: np.ndarray, risk: np.ndarray,
                       fold: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray]:
    """
    Pair matrices for Harrell's C. Each entry compares patient i, who had the event first, with
    patient j. Pairs from different folds are excluded because their scores come from different fits.
    """
    comparable = event[:, None].astype(bool) & (time[:, None] < time[None, :])
    if fold is not None:
        comparable &= fold[:, None] == fold[None, :]
    difference = risk[:, None] - risk[None, :]
    concordant = comparable * ((difference > 0) + 0.5 * (difference == 0))
    return comparable.astype(np.float32), concordant.astype(np.float32)


def concordance(time: np.ndarray, event: np.ndarray, risk: np.ndarray, fold: Optional[np.ndarray] = None) -> float:
    comparable, concordant = concordance_counts(time, event, risk, fold)
    total = comparable.sum()
    return float(concordant.sum() / total) if total else float("nan")


def paired_concordance_bootstrap(time: np.ndarray, event: np.ndarray, risk_a: np.ndarray, risk_b: np.ndarray,
                                 fold: np.ndarray, seed: int, n_boot: int = 500) -> Dict[str, object]:
    """Patient bootstrap of C for both models and of (A - B) on the same resamples."""
    comparable, concordant_a = concordance_counts(time, event, risk_a, fold)
    _, concordant_b = concordance_counts(time, event, risk_b, fold)
    rng = np.random.default_rng(seed)
    n = len(time)
    a_values, b_values = [], []
    for _ in range(n_boot):
        weight = np.bincount(rng.integers(0, n, n), minlength=n).astype(np.float32)
        total = weight @ comparable @ weight
        if total > 0:
            a_values.append(float(weight @ concordant_a @ weight / total))
            b_values.append(float(weight @ concordant_b @ weight / total))
    a, b = np.array(a_values), np.array(b_values)
    delta = a - b
    return {
        "a_ci95": [float(np.percentile(a, 2.5)), float(np.percentile(a, 97.5))],
        "b_ci95": [float(np.percentile(b, 2.5)), float(np.percentile(b, 97.5))],
        "delta_ci95": [float(np.percentile(delta, 2.5)), float(np.percentile(delta, 97.5))],
        "p_no_gain": float((np.sum(delta <= 0) + 1) / (len(delta) + 1)),
    }


@dataclass
class GenomeMap:
    """Standardizes chosen genes and projects them onto principal components fitted on training rows."""
    gene_index: np.ndarray
    mean: np.ndarray
    std: np.ndarray
    components: np.ndarray
    scale: np.ndarray

    @classmethod
    def fit(cls, X: np.ndarray, gene_index: np.ndarray, k: int, seed: int = 42) -> "GenomeMap":
        subset = X[:, gene_index]
        mean = subset.mean(axis=0)
        std = np.maximum(subset.std(axis=0), MIN_STD)
        k = min(k, subset.shape[0] - 1, subset.shape[1])
        _, s, vt = randomized_svd((subset - mean) / std, n_components=k, n_iter=4, random_state=seed)
        return cls(gene_index, mean, std, vt.astype(np.float32), np.maximum(s / np.sqrt(subset.shape[0]), 1e-6))

    def standardized(self, X: np.ndarray) -> np.ndarray:
        return (X[:, self.gene_index] - self.mean) / self.std

    def transform(self, X: np.ndarray) -> np.ndarray:
        return self.standardized(X) @ self.components.T / self.scale

    def residual(self, X: np.ndarray) -> np.ndarray:
        """Per-gene root mean squared error left after projection. Large values mean unfamiliar tissue."""
        z = self.standardized(X)
        return np.sqrt(np.mean((z - z @ self.components.T @ self.components) ** 2, axis=1))

    def gene_weights(self, coefficients: np.ndarray) -> np.ndarray:
        """Expresses a linear model on the components as a weight for each standardized gene."""
        return (coefficients / self.scale) @ self.components


@dataclass
class ClinicalMap:
    """Median imputation and scaling for clinical variables, fitted on training rows."""
    columns: List[str]
    median: np.ndarray
    std: np.ndarray

    @classmethod
    def fit(cls, values: np.ndarray, columns: List[str]) -> "ClinicalMap":
        keep = [i for i in range(values.shape[1]) if np.sum(~np.isnan(values[:, i])) >= 2]
        median = np.nanmedian(values[:, keep], axis=0)
        filled = np.where(np.isnan(values[:, keep]), median, values[:, keep])
        return cls([columns[i] for i in keep], median, np.maximum(filled.std(axis=0), 1e-6))

    def transform(self, frame_values: np.ndarray, all_columns: List[str]) -> np.ndarray:
        index = [all_columns.index(c) for c in self.columns]
        values = frame_values[:, index]
        return (np.where(np.isnan(values), self.median, values) - self.median) / self.std


def reject_rate_quantile(residuals: np.ndarray, quantile: float = 0.995) -> float:
    return float(np.quantile(residuals, quantile))


def benjamini_hochberg(p_values: np.ndarray) -> np.ndarray:
    p = np.asarray(p_values, dtype=float)
    adjusted = np.full(len(p), np.nan)
    valid = np.where(~np.isnan(p))[0]
    if len(valid) == 0:
        return adjusted
    order = valid[np.argsort(p[valid])]
    ranked = p[order] * len(valid) / np.arange(1, len(valid) + 1)
    adjusted[order] = np.minimum(1.0, np.minimum.accumulate(ranked[::-1])[::-1])
    return adjusted
