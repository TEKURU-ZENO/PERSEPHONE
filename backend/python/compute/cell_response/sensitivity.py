"""
Scoring for the CellGemma drug-sensitivity test (research/preregistration/cellgemma.md).

For each held-out drug, cell lines are ranked by a score; the measure is the Spearman correlation between that
score and observed sensitivity (−LN_IC50). Two scores are compared:

- CellGemma: −(mean predicted log-fold change over the proliferation genes), so a larger predicted fall in
  proliferation means "more sensitive".
- Baseline: a ridge regression on the drug's target alterations and the cell line's mutations, trained on the
  training drugs only.
"""
from __future__ import annotations

import hashlib
from typing import Dict, List, Sequence, Tuple

import numpy as np
from scipy.stats import rankdata, spearmanr

TEST_SALT, LINE_SALT, FOLD_SALT = "persephone-cellgemma-v1:", "persephone-cellgemma-lines-v1:", "persephone-cellgemma-cv-v1:"
TEST_FRACTION = 0.30
ALPHAS = (0.1, 1.0, 10.0, 100.0, 1000.0)


def _u(salt: str, key: str) -> float:
    return int(hashlib.sha256(f"{salt}{key}".encode()).hexdigest()[:8], 16) / 16 ** 8


def split_of_drug(name: str) -> str:
    return "test" if _u(TEST_SALT, name) < TEST_FRACTION else "train"


def fold_of_drug(name: str, folds: int = 5) -> int:
    return min(folds - 1, int(folds * _u(FOLD_SALT, name)))


def lines_for(drug: str, lines: Sequence[str], m: int) -> List[str]:
    """The m cell lines with the lowest hash for this drug: a fixed, drug-specific sample."""
    return sorted(lines, key=lambda line: (_u(LINE_SALT, f"{drug}:{line}"), line))[:m]


def baseline_features(targets: Sequence[str], features: Dict[str, float], mutation_columns: Sequence[str],
                      cna_columns: Sequence[Tuple[str, str, List[str]]]) -> np.ndarray:
    """
    [any target mutated, any target in a gained region, any target in a lost region, MSI] + the line's mutation
    flags. cna_columns are (column, kind, genes). Nothing about the drug beyond its targets is used.
    """
    targets = {t.upper() for t in targets}
    mutated = any(features.get(f"{t}_mut", 0.0) > 0 for t in targets)
    gained = any(features.get(col, 0.0) > 0 and kind == "gain" and targets & set(genes) for col, kind, genes in cna_columns)
    lost = any(features.get(col, 0.0) > 0 and kind == "loss" and targets & set(genes) for col, kind, genes in cna_columns)
    head = [float(mutated), float(gained), float(lost), float(features.get("MSI_FACTOR", 0.0))]
    return np.array(head + [float(features.get(c, 0.0)) for c in mutation_columns])


def within_drug_z(values: np.ndarray) -> np.ndarray:
    sd = values.std()
    return (values - values.mean()) / (sd if sd > 0 else 1.0)


def fit_ridge(x: np.ndarray, y: np.ndarray, alpha: float) -> np.ndarray:
    """Ridge with an unpenalised intercept; returns [intercept, weights...]."""
    mu_x, mu_y = x.mean(axis=0), y.mean()
    xc = x - mu_x
    w = np.linalg.solve(xc.T @ xc + alpha * np.eye(x.shape[1]), xc.T @ (y - mu_y))
    return np.concatenate([[mu_y - mu_x @ w], w])


def predict_ridge(coef: np.ndarray, x: np.ndarray) -> np.ndarray:
    return coef[0] + x @ coef[1:]


def drug_spearman(score: Sequence[float], sensitivity: Sequence[float]) -> float:
    """Spearman ρ; 0.0 when either side is constant (no ranking information), which counts as no skill."""
    score, sensitivity = np.asarray(score, dtype=float), np.asarray(sensitivity, dtype=float)
    if np.ptp(score) == 0 or np.ptp(sensitivity) == 0:
        return 0.0
    return float(spearmanr(score, sensitivity).statistic)


def choose_alpha(rows: Dict[str, Tuple[np.ndarray, np.ndarray]], folds: int = 5) -> Tuple[float, Dict[float, float]]:
    """rows: drug → (features, within-drug z sensitivity). Picks the alpha with the best mean held-out-drug ρ."""
    scores = {}
    for alpha in ALPHAS:
        rhos = []
        for fold in range(folds):
            train = [d for d in rows if fold_of_drug(d, folds) != fold]
            held = [d for d in rows if fold_of_drug(d, folds) == fold]
            if not train or not held:
                continue
            coef = fit_ridge(np.vstack([rows[d][0] for d in train]), np.concatenate([rows[d][1] for d in train]), alpha)
            rhos += [drug_spearman(predict_ridge(coef, rows[d][0]), rows[d][1]) for d in held]
        scores[alpha] = float(np.mean(rhos))
    best = max(ALPHAS, key=lambda a: (scores[a], -a))
    return best, scores


def bootstrap_mean(diffs: Sequence[float], resamples: int = 10_000, seed: int = 42) -> Dict[str, float]:
    diffs = np.asarray(diffs, dtype=float)
    gen = np.random.default_rng(seed)
    boots = np.sort([gen.choice(diffs, size=len(diffs), replace=True).mean() for _ in range(resamples)])
    lo, hi = int(0.025 * resamples), int(0.975 * resamples) - 1
    return {"estimate": round(float(diffs.mean()), 4), "low": round(float(boots[lo]), 4), "high": round(float(boots[hi]), 4), "drugs": int(len(diffs))}


def claim(interval: Dict[str, float]) -> str:
    """Higher ρ is better: "better" only if the whole interval is above 0."""
    if interval["low"] > 0:
        return "better"
    if interval["high"] < 0:
        return "worse"
    return "no difference shown"


def residual_agreement(a: np.ndarray, b: np.ndarray) -> float:
    """Pearson r of two predicted residual vectors over the genes either one changes; 0.0 if there are none."""
    mask = (a != 0) | (b != 0)
    if mask.sum() < 3 or np.ptp(a[mask]) == 0 or np.ptp(b[mask]) == 0:
        return 0.0
    return float(np.corrcoef(a[mask], b[mask])[0, 1])


def ranks(values: Sequence[float]) -> np.ndarray:
    return rankdata(values)
