"""
backend/python/compute/tumor_intelligence/outcome_v2.py

Small survival signatures and Cycle 1 relapse features. The design is fixed in
research/preregistration/outcome_v2.md. Fresh cohorts are read only by scripts/validate_outcome_models.py.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS, get_cancer
from backend.python.compute.tumor_intelligence.cancer_models import concordance, cox_fit
from backend.python.compute.tumor_intelligence.cancer_trainer import CLINICAL_PENALTY, OUTER_FOLDS, _group_folds
from backend.python.compute.tumor_intelligence.cancer_typer import LOG, RANK, RANK_SCALE, TCGA, TUMOR, load_cache, within_sample_ranks
from backend.python.compute.tumor_intelligence.datasets import DATA_DIR
from backend.python.compute.tumor_intelligence.external_validation import load_external_cohort
from backend.python.compute.tumor_intelligence.genomic_data import clinical_table, load_outcomes

OUTCOME_DIR = DATA_DIR / "models" / "tumor_intelligence" / "outcome_v2"
MIN_TRAINING_EVENTS = 40
MIN_TEST_EVENTS = 20
GENE_COUNTS = (20, 50, 200)
GENE_PENALTIES = (10.0, 100.0, 1000.0)
TRANSFORMS = (LOG, RANK)
OUTSIDE_COHORTS = ("CPTAC-3", "CGCI-HTMCP-CC", "APOLLO-LUAD")

Progress = Optional[Callable[[str], None]]


@dataclass(frozen=True)
class SurvivalConfig:
    transform: str
    genes: int
    penalty: float

    @property
    def name(self) -> str:
        return f"{self.transform}_{self.genes}genes_penalty{self.penalty:g}"


CONFIGS = [SurvivalConfig(t, g, p) for t in TRANSFORMS for g in GENE_COUNTS for p in GENE_PENALTIES]


def martingale_residuals(time: np.ndarray, event: np.ndarray) -> np.ndarray:
    """Residuals of the no-covariate model: event minus cumulative hazard, from Nelson-Aalen."""
    order = np.argsort(time, kind="stable")
    sorted_time = time[order]
    sorted_event = event[order].astype(float)
    n = len(time)
    at_risk = n - np.searchsorted(sorted_time, sorted_time, side="left")
    increments = np.zeros(n)
    for index in range(n):
        if sorted_event[index]:
            increments[index] = 1.0 / at_risk[index]
    hazard = np.cumsum(increments)
    last_at_time = np.searchsorted(sorted_time, sorted_time, side="right") - 1
    residuals = np.empty(n)
    residuals[order] = sorted_event - hazard[last_at_time]
    return residuals


def rank_genes(X: np.ndarray, time: np.ndarray, event: np.ndarray) -> np.ndarray:
    """Genes by the strength of their association with survival, strongest first. Silent genes rank last."""
    residual = martingale_residuals(time, event)
    residual = residual - residual.mean()
    centered = X - X.mean(axis=0)
    spread = np.sqrt((centered ** 2).sum(axis=0))
    with np.errstate(divide="ignore", invalid="ignore"):
        association = np.abs(centered.T @ residual) / (spread * np.sqrt((residual ** 2).sum()))
    return np.argsort(-np.nan_to_num(association))


def fill_age(age: np.ndarray, median: float) -> np.ndarray:
    return np.where(np.isnan(age), median, age)


def fit_signature(X: np.ndarray, age: np.ndarray, time: np.ndarray, event: np.ndarray, genes: int, penalty: float, order: Optional[np.ndarray] = None) -> Dict:
    """Age plus the top genes. The gene choice and scaling come only from the rows given."""
    chosen = (rank_genes(X, time, event) if order is None else order)[:genes]
    age_median = float(np.nanmedian(age))
    filled = fill_age(age, age_median)
    age_mean, age_std = float(filled.mean()), max(float(filled.std()), 1e-6)
    subset = X[:, chosen]
    mean, std = subset.mean(axis=0), np.maximum(subset.std(axis=0), 1e-6)
    design = np.hstack([((filled - age_mean) / age_std)[:, None], (subset - mean) / std])
    beta = cox_fit(design, time, event, np.array([CLINICAL_PENALTY] + [penalty] * len(chosen)))
    return {"genes": chosen, "mean": mean, "std": std, "beta": beta, "age_median": age_median, "age_mean": age_mean, "age_std": age_std}


def fit_age_only(age: np.ndarray, time: np.ndarray, event: np.ndarray) -> Dict:
    median = float(np.nanmedian(age))
    filled = fill_age(age, median)
    mean, std = float(filled.mean()), max(float(filled.std()), 1e-6)
    beta = cox_fit(((filled - mean) / std)[:, None], time, event, np.array([CLINICAL_PENALTY]))
    return {"beta": beta, "age_median": median, "age_mean": mean, "age_std": std}


def signature_risk(model: Dict, X: np.ndarray, age: np.ndarray) -> np.ndarray:
    filled = (fill_age(age, model["age_median"]) - model["age_mean"]) / model["age_std"]
    genes = (X[:, model["genes"]] - model["mean"]) / model["std"]
    return filled * model["beta"][0] + genes @ model["beta"][1:]


def age_risk(model: Dict, age: np.ndarray) -> np.ndarray:
    return (fill_age(age, model["age_median"]) - model["age_mean"]) / model["age_std"] * model["beta"][0]


def _features(matrix: np.ndarray, rows: np.ndarray, transform: str) -> np.ndarray:
    picked = np.asarray(matrix[rows], dtype=np.float32)
    return picked / RANK_SCALE if transform == RANK else picked


def outcome_features_for(values: np.ndarray, transform: str) -> np.ndarray:
    return within_sample_ranks(values) if transform == RANK else np.nan_to_num(values, nan=0.0).astype(np.float32)


def tcga_rows(code: str, meta_arrays: Dict, outcomes: pd.DataFrame, clinical: pd.DataFrame) -> Optional[Dict]:
    """One tumor per TCGA patient with survival, or None if this cancer has too few deaths."""
    records = outcomes[outcomes["cancer"] == code].drop_duplicates("patient").set_index("patient")
    rows = np.where((meta_arrays["labels"] == code) & (meta_arrays["cohorts"] == TCGA) & (meta_arrays["tissues"] == TUMOR))[0]
    seen, keep, patients = set(), [], []
    for row in rows:
        patient = meta_arrays["patients"][row]
        if patient in records.index and patient not in seen:
            seen.add(patient)
            keep.append(row)
            patients.append(patient)
    if not keep:
        return None
    time = pd.to_numeric(records["OS.time"], errors="coerce").reindex(patients).values
    event = pd.to_numeric(records["OS"], errors="coerce").reindex(patients).values
    usable = ~np.isnan(time) & ~np.isnan(event) & (time > 0)
    if event[usable].sum() < MIN_TRAINING_EVENTS:
        return None
    age = pd.to_numeric(clinical["age"], errors="coerce").reindex(patients).values if "age" in clinical else np.full(len(patients), np.nan)
    return {"rows": np.array(keep)[usable], "time": time[usable].astype(float), "event": event[usable].astype(int), "age": age[usable].astype(float),
            "patients": np.array(patients)[usable]}


def outside_rows(code: str, cohort_tables: Dict[str, pd.DataFrame], meta_arrays: Dict) -> Optional[Dict]:
    """One tumor per outside patient for this cancer, across used cohorts, if there are enough deaths."""
    rows, time, event, age = [], [], [], []
    for project, table in cohort_tables.items():
        records = table[(table["cancer"] == code) & (table["tissue"] == "TUMOR")].dropna(subset=["os_time", "os_event"])
        records = records[records["os_time"] > 0].drop_duplicates("patient").set_index("patient")
        seen = set()
        candidates = np.where((meta_arrays["labels"] == code) & (meta_arrays["cohorts"] == project) & (meta_arrays["tissues"] == TUMOR))[0]
        for row in candidates:
            patient = meta_arrays["patients"][row]
            if patient in records.index and patient not in seen:
                seen.add(patient)
                rows.append(row)
                time.append(float(records.loc[patient, "os_time"]))
                event.append(int(records.loc[patient, "os_event"]))
                age.append(float(records.loc[patient, "age"]))
    if sum(event) < MIN_TEST_EVENTS:
        return None
    return {"rows": np.array(rows), "time": np.array(time), "event": np.array(event), "age": np.array(age)}


def train_outcome_models(seed: int = 42, progress: Progress = None, directory: Path = OUTCOME_DIR) -> Dict:
    log_matrix, rank_matrix, meta = load_cache()
    matrices = {LOG: log_matrix, RANK: rank_matrix}
    arrays = {key: np.array(meta[key]) for key in ("labels", "cohorts", "tissues", "patients")}
    outcomes = load_outcomes()
    cohort_tables = {project: load_external_cohort(project) for project in OUTSIDE_COHORTS}

    data: Dict[str, Dict] = {}
    for code in sorted(CANCERS):
        entry = tcga_rows(code, arrays, outcomes, clinical_table(get_cancer(code), outcomes))
        if entry:
            entry["outside"] = outside_rows(code, cohort_tables, arrays)
            data[code] = entry

    tcga_gains: Dict[str, List[float]] = {c.name: [] for c in CONFIGS}
    outside_gains: Dict[str, List[float]] = {c.name: [] for c in CONFIGS}
    for code, entry in data.items():
        if progress:
            progress(f"Selection: {code}, {int(entry['event'].sum())} deaths")
        time, event, age = entry["time"], entry["event"], entry["age"]
        folds = _group_folds(event, entry["patients"], OUTER_FOLDS, seed)
        age_oof = np.full(len(time), np.nan)
        for fold in range(OUTER_FOLDS):
            train = np.where(folds != fold)[0]
            test = np.where(folds == fold)[0]
            if len(test) and event[train].sum() >= 5:
                age_oof[test] = age_risk(fit_age_only(age[train], time[train], event[train]), age[test])
        for transform in TRANSFORMS:
            X = _features(matrices[transform], entry["rows"], transform)
            oof = {c.name: np.full(len(time), np.nan) for c in CONFIGS if c.transform == transform}
            for fold in range(OUTER_FOLDS):
                train = np.where(folds != fold)[0]
                test = np.where(folds == fold)[0]
                if not len(test) or event[train].sum() < 5:
                    continue
                order = rank_genes(X[train], time[train], event[train])
                for config in CONFIGS:
                    if config.transform == transform:
                        model = fit_signature(X[train], age[train], time[train], event[train], config.genes, config.penalty, order)
                        oof[config.name][test] = signature_risk(model, X[test], age[test])
            scored = ~np.isnan(age_oof)
            reference = concordance(time[scored], event[scored], age_oof[scored])
            for name, risk in oof.items():
                tcga_gains[name].append(concordance(time[scored], event[scored], risk[scored]) - reference)

            outside = entry["outside"]
            if outside is not None:
                order = rank_genes(X, time, event)
                outside_X = _features(matrices[transform], outside["rows"], transform)
                age_model = fit_age_only(age, time, event)
                base = concordance(outside["time"], outside["event"], age_risk(age_model, outside["age"]))
                for config in CONFIGS:
                    if config.transform == transform:
                        model = fit_signature(X, age, time, event, config.genes, config.penalty, order)
                        outside_gains[config.name].append(concordance(outside["time"], outside["event"], signature_risk(model, outside_X, outside["age"])) - base)

    scores = {c.name: float((np.mean(tcga_gains[c.name]) + np.mean(outside_gains[c.name])) / 2) for c in CONFIGS}
    chosen = max(CONFIGS, key=lambda c: scores[c.name])

    models: Dict[str, Dict] = {}
    for code, entry in data.items():
        if progress:
            progress(f"Final fit: {code}")
        X = _features(matrices[chosen.transform], entry["rows"], chosen.transform)
        models[code] = {
            "signature": fit_signature(X, entry["age"], entry["time"], entry["event"], chosen.genes, chosen.penalty),
            "age": fit_age_only(entry["age"], entry["time"], entry["event"]),
            "n_patients": int(len(entry["time"])), "n_events": int(entry["event"].sum()),
        }

    artifact = {
        "trained_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "seed": seed, "genes": meta["genes"],
        "config": chosen.name, "transform": chosen.transform, "selection_scores": scores,
        "tcga_gain_mean": float(np.mean(tcga_gains[chosen.name])), "outside_gain_mean": float(np.mean(outside_gains[chosen.name])),
        "outside_cancers_in_selection": sum(1 for e in data.values() if e["outside"] is not None), "models": models,
    }
    directory.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, directory / "outcome_models.joblib", compress=3)
    return artifact


def cycle1_features(days: np.ndarray, psa: np.ndarray) -> Dict[str, float]:
    """Cycle 1 summaries from observed PSA only. Decline is log PSA lost per 100 days to the nadir."""
    observed = ~np.isnan(psa)
    days, psa = np.asarray(days, dtype=float)[observed], np.asarray(psa, dtype=float)[observed]
    nadir_index = int(np.argmin(psa))
    log_psa = np.log(psa + 0.01)
    elapsed = days[nadir_index] - days[0]
    return {
        "log_nadir": float(log_psa[nadir_index]),
        "time_to_nadir": float(elapsed),
        "decline_rate": float((log_psa[0] - log_psa[nadir_index]) / max(elapsed, 1.0) * 100.0),
        "log_baseline": float(log_psa[0]),
    }


RELAPSE_CANDIDATES = {
    "nadir": ("log_nadir",),
    "nadir_time": ("log_nadir", "time_to_nadir"),
    "nadir_decline": ("log_nadir", "decline_rate"),
    "nadir_baseline": ("log_nadir", "log_baseline"),
}


def _fit_logistic(X: np.ndarray, y: np.ndarray) -> Tuple[LogisticRegression, np.ndarray, np.ndarray]:
    mean, std = X.mean(axis=0), np.maximum(X.std(axis=0), 1e-6)
    return LogisticRegression(C=1.0, max_iter=1000).fit((X - mean) / std, y), mean, std


def _predict(fitted: Tuple[LogisticRegression, np.ndarray, np.ndarray], X: np.ndarray) -> np.ndarray:
    model, mean, std = fitted
    return model.decision_function((X - mean) / std)


def leave_one_out_scores(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    scores = np.zeros(len(y))
    for index in range(len(y)):
        train = np.arange(len(y)) != index
        scores[index] = _predict(_fit_logistic(X[train], y[train]), X[[index]])[0]
    return scores


def paired_auroc_difference(y: np.ndarray, a: np.ndarray, b: np.ndarray, seed: int, n_boot: int = 2000) -> Dict[str, float]:
    generator = np.random.default_rng(seed)
    differences = []
    for _ in range(n_boot):
        rows = generator.integers(0, len(y), len(y))
        if 0 < y[rows].sum() < len(y):
            differences.append(roc_auc_score(y[rows], a[rows]) - roc_auc_score(y[rows], b[rows]))
    return {"estimate": float(roc_auc_score(y, a) - roc_auc_score(y, b)), "low": float(np.percentile(differences, 2.5)), "high": float(np.percentile(differences, 97.5))}


def compare_relapse_features(table: pd.DataFrame, seed: int = 42) -> Dict:
    """table has cohort, relapsed and the Cycle 1 features. Everything here is exploratory, as the design says."""
    y = table["relapsed"].values.astype(int)
    results: Dict[str, Dict] = {}
    baseline = None
    for name, columns in RELAPSE_CANDIDATES.items():
        X = table[list(columns)].values.astype(float)
        scores = leave_one_out_scores(X, y)
        if name == "nadir":
            baseline = scores
        entry: Dict = {"features": list(columns), "auroc": float(roc_auc_score(y, scores))}
        if name != "nadir":
            entry["difference_from_nadir"] = paired_auroc_difference(y, scores, baseline, seed)
        transfer = {}
        for train_cohort, test_cohort in (("Bruchovsky_et_al", "Shaw_et_al"), ("Shaw_et_al", "Bruchovsky_et_al")):
            train, test = table["cohort"].values == train_cohort, table["cohort"].values == test_cohort
            if train.any() and test.any() and 0 < y[test].sum() < test.sum():
                transfer[f"{train_cohort} to {test_cohort}"] = float(roc_auc_score(y[test], _predict(_fit_logistic(X[train], y[train]), X[test])))
        entry["between_cohorts"] = transfer
        results[name] = entry
    return {"patients": int(len(y)), "relapses": int(y.sum()), "candidates": results}
