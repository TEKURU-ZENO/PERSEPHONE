"""
backend/python/compute/tumor_intelligence/cancer_trainer.py

Trains one specialist per cancer type and validates it on tissue source sites held out from training.

Each specialist has up to three parts, and a part is refused when its data cannot support it:
  - tumor vs normal tissue, which needs enough normal samples,
  - outcome risk, which needs enough events and must beat clinical variables to be used,
  - a genome-wide gene table combining mutation, copy number, expression and Atlas evidence.
"""

from __future__ import annotations

import datetime
import json
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

import joblib
import numpy as np
import pandas as pd
import sklearn
from scipy.stats import binomtest, norm, rankdata, ttest_ind, ttest_rel
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import GroupKFold, StratifiedGroupKFold

from backend.python.compute.tumor_intelligence.cancer_catalog import CancerType, get_cancer
from backend.python.compute.tumor_intelligence.cancer_models import (
    ClinicalMap,
    GenomeMap,
    benjamini_hochberg,
    concordance,
    cox_fit,
    cox_score_z,
    paired_concordance_bootstrap,
    reject_rate_quantile,
)
from backend.python.compute.tumor_intelligence.datasets import DATA_DIR
from backend.python.compute.tumor_intelligence.genomic_data import (
    ExpressionMatrix,
    atlas_panel,
    clinical_table,
    load_atlas,
    load_copy_number,
    load_expression,
    load_mutations,
    load_oncokb,
    load_robust_genes,
    load_outcomes,
    patient_of,
    sample_type,
    site_of,
)
from backend.python.compute.tumor_intelligence.malignancy_model import (
    _call,
    _expected_calibration_error,
    _safety_thresholds,
    bootstrap_ci,
)
from backend.python.compute.tumor_intelligence.trainer import git_commit

SPECIALIST_DIR = DATA_DIR / "models" / "tumor_intelligence" / "cancers"
NORMAL_TISSUE_CODE = "11"
MIN_NORMALS = 10
MIN_NORMAL_SITES = 3
MIN_EVENTS = 40
OUTER_FOLDS = 5
INNER_FOLDS = 3
MIN_SITES = 5
TRANSCRIPTOME_PCS = 30
PANEL_PCS = 20
REFERENCE_PCS = 20
CLINICAL_PENALTY = 0.01
GENOMIC_PENALTIES = (10.0, 100.0, 1000.0)
MUTATION_FEATURE_MIN_FREQUENCY = 0.05
MAX_MUTATION_FEATURES = 30
HYPERMUTATOR_LIMIT = 1000
DRIVER_MIN_MUTATION_FREQUENCY = 0.03
DRIVER_MIN_COPY_FREQUENCY = 0.05
COPY_EXPRESSION_MIN_CORRELATION = 0.5
SELECTION_FDR = 0.05
HOTSPOT_MIN_SAMPLES = 3
HOTSPOT_MIN_FREQUENCY = 0.02
HOTSPOT_MIN_SHARE = 0.25
MAX_SITE_SHARE = 0.5
TARGET_MIN_LOG2_FC = 1.0
TARGET_FDR = 0.01
FEATURE_SETS = ("clinical", "atlas_panel", "transcriptome", "transcriptome_mutations")

Progress = Optional[Callable[[str], None]]


def _say(progress: Progress, message: str) -> None:
    if progress:
        progress(message)


@lru_cache(maxsize=1)
def _shared_sources() -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, Dict[str, str]]:
    return load_outcomes(), load_mutations(), load_atlas(), load_oncokb()


def _group_folds(labels: np.ndarray, groups: np.ndarray, n_splits: int, seed: int) -> np.ndarray:
    folds = np.zeros(len(labels), dtype=int)
    try:
        splitter = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
        splits = list(splitter.split(np.zeros(len(labels)), labels, groups))
    except ValueError:
        splits = list(GroupKFold(n_splits=n_splits).split(np.zeros(len(labels)), labels, groups))
    for index, (_, test) in enumerate(splits):
        folds[test] = index
    return folds


def _site_is_usable(barcodes: List[str]) -> bool:
    """Holding out a site that holds most patients would leave too little to train on."""
    _, counts = np.unique([site_of(b) for b in barcodes], return_counts=True)
    return len(counts) >= MIN_SITES and counts.max() / counts.sum() <= MAX_SITE_SHARE


def _validation_groups(barcodes: List[str], labels: np.ndarray) -> Tuple[np.ndarray, str]:
    """Holds out whole sites when there are enough of them, otherwise whole patients."""
    sites = np.array([site_of(b) for b in barcodes])
    positive_sites = len(set(sites[labels == 0])), len(set(sites[labels == 1]))
    if _site_is_usable(barcodes) and min(positive_sites) >= MIN_NORMAL_SITES:
        return sites, "held_out_sites"
    return np.array([patient_of(b) for b in barcodes]), "held_out_patients"


def _select_primary_tumors(cancer: CancerType, expression_samples: List[str]) -> List[int]:
    """One tumor per patient, preferring the earlier listed sample type."""
    chosen: Dict[str, Tuple[int, int]] = {}
    for index, barcode in enumerate(expression_samples):
        kind = sample_type(barcode)
        if kind in cancer.primary_sample_types:
            rank = cancer.primary_sample_types.index(kind)
            patient = patient_of(barcode)
            if patient not in chosen or rank < chosen[patient][0]:
                chosen[patient] = (rank, index)
    return sorted(index for _, index in chosen.values())


def _fit_tissue_model(X: np.ndarray, y: np.ndarray, gene_index: np.ndarray, k: int, seed: int) -> Tuple[GenomeMap, LogisticRegression]:
    genome = GenomeMap.fit(X, gene_index, k, seed)
    return genome, LogisticRegression(C=1.0, class_weight="balanced", max_iter=3000).fit(genome.transform(X), y)


def _best_single_gene(X: np.ndarray, y: np.ndarray) -> int:
    """The gene with the best training AUROC in either direction, which is a fair simple baseline."""
    positives = int((y == 1).sum())
    negatives = len(y) - positives
    auc = (rankdata(X, axis=0)[y == 1].sum(axis=0) - positives * (positives + 1) / 2) / (positives * negatives)
    return int(np.argmax(np.abs(auc - 0.5)))


def train_tumor_vs_normal(cancer: CancerType, expression, tumors: List[int], normals: List[int], clinical: pd.DataFrame,
                          panel_index: np.ndarray, seed: int) -> Dict:
    if len(normals) < MIN_NORMALS:
        return {"status": "refused",
                "reason": f"Only {len(normals)} normal tissue samples are available; at least {MIN_NORMALS} are required."}

    rows = np.array(tumors + normals)
    X = expression.values[rows]
    y = np.array([1] * len(tumors) + [0] * len(normals))
    barcodes = [expression.samples[i] for i in rows]
    groups, scheme = _validation_groups(barcodes, y)
    folds = _group_folds(y, groups, OUTER_FOLDS, seed)
    all_genes = np.arange(X.shape[1])

    oof = np.full(len(y), np.nan)
    oof_panel = np.full(len(y), np.nan)
    oof_single = np.full(len(y), np.nan)
    calls = np.full(len(y), "UNSCORED", dtype=object)
    for fold in range(OUTER_FOLDS):
        train, test = np.where(folds != fold)[0], np.where(folds == fold)[0]
        if len(test) == 0 or np.bincount(y[train], minlength=2).min() < 2:
            continue
        genome, model = _fit_tissue_model(X[train], y[train], all_genes, TRANSCRIPTOME_PCS, seed)
        oof[test] = model.predict_proba(genome.transform(X[test]))[:, 1]
        panel_genome, panel_model = _fit_tissue_model(X[train], y[train], panel_index, PANEL_PCS, seed)
        oof_panel[test] = panel_model.predict_proba(panel_genome.transform(X[test]))[:, 1]
        gene = _best_single_gene(X[train], y[train])
        gene_model = LogisticRegression(class_weight="balanced", max_iter=2000).fit(X[train][:, [gene]], y[train])
        oof_single[test] = gene_model.predict_proba(X[test][:, [gene]])[:, 1]

        # Decision thresholds come from inside the training fold, so the test site never sets them.
        inner = _group_folds(y[train], groups[train], INNER_FOLDS, seed)
        inner_p = np.full(len(train), np.nan)
        for part in range(INNER_FOLDS):
            fit_rows = np.where(inner != part)[0]
            score_rows = np.where(inner == part)[0]
            if len(score_rows) and np.bincount(y[train][fit_rows], minlength=2).min() >= 2:
                g, m = _fit_tissue_model(X[train][fit_rows], y[train][fit_rows], all_genes, TRANSCRIPTOME_PCS, seed)
                inner_p[score_rows] = m.predict_proba(g.transform(X[train][score_rows]))[:, 1]
        scored = ~np.isnan(inner_p)
        calls[test] = _call(oof[test], _safety_thresholds(y[train][scored], inner_p[scored]))

    scored = ~np.isnan(oof)
    y_s, p_s, calls_s = y[scored], oof[scored], calls[scored]
    decided = calls_s != "INDETERMINATE"
    stage = clinical["stage"].reindex([patient_of(b) for b in barcodes]).values if "stage" in clinical else np.full(len(y), np.nan)
    stage_s = stage[scored]
    stage_one = (y_s == 1) & (stage_s == 1)
    early_auroc = None
    if stage_one.sum() >= 10:
        keep = stage_one | (y_s == 0)
        early_auroc = float(roc_auc_score(y_s[keep], p_s[keep]))

    final_genome, final_model = _fit_tissue_model(X, y, all_genes, TRANSCRIPTOME_PCS, seed)
    weights = final_genome.gene_weights(final_model.coef_[0])
    top = np.argsort(-np.abs(weights))[:25]
    scored_rows = np.where(scored)[0]
    thresholds = _safety_thresholds(y_s, p_s)
    rng = np.random.default_rng(seed)
    examples = []
    for label, name in ((0, "NORMAL_TISSUE"), (1, "TUMOR")):
        for i in rng.choice(scored_rows[y_s == label], size=min(3, int((y_s == label).sum())), replace=False):
            examples.append({"barcode": barcodes[i], "recorded": name, "probability": float(oof[i]), "call": str(calls[i])})

    return {
        "status": "trained",
        "validation_scheme": scheme,
        "metrics": {
            "n_tumor": int(len(tumors)), "n_normal": int(len(normals)), "n_scored": int(scored.sum()),
            "auroc": float(roc_auc_score(y_s, p_s)),
            "auroc_ci95": bootstrap_ci(y_s, p_s, roc_auc_score, seed, n_boot=500),
            "atlas_panel_auroc": float(roc_auc_score(y_s, oof_panel[scored])),
            "n_panel_genes": int(len(panel_index)),
            "single_gene_auroc": float(roc_auc_score(y_s, oof_single[scored])),
            "brier": float(brier_score_loss(y_s, p_s)),
            "ece": _expected_calibration_error(y_s, p_s),
            "decided_fraction": float(decided.mean()),
            "tumors_called_tumor": float(np.mean(calls_s[y_s == 1] == "MALIGNANT")),
            "missed_tumors": int(np.sum((calls_s == "BENIGN") & (y_s == 1))),
            "false_tumor_calls": int(np.sum((calls_s == "MALIGNANT") & (y_s == 0))),
            "stage1_n": int(stage_one.sum()),
            "stage1_auroc": early_auroc,
            "stage1_called_tumor": float(np.mean(calls_s[stage_one] == "MALIGNANT")) if stage_one.sum() >= 10 else None,
        },
        "model": {
            "mean": final_genome.mean, "std": final_genome.std, "weights": weights.astype(np.float32),
            "intercept": float(final_model.intercept_[0]), "thresholds": thresholds,
        },
        "top_genes": [{"gene": expression.genes[i], "weight": float(weights[i])} for i in top],
        "single_gene": expression.genes[_best_single_gene(X, y)],
        "held_out_examples": examples,
    }


class _FoldFeatures:
    """Everything a survival fit derives from data, fitted only on the fold's training rows."""

    def __init__(self, X, clinical_values, clinical_columns, mutation_matrix, mutation_genes, panel_index, train, seed):
        self.X, self.clinical_values, self.clinical_columns = X, clinical_values, clinical_columns
        self.mutation_matrix = mutation_matrix
        self.clinical = ClinicalMap.fit(clinical_values[train], clinical_columns)
        self.transcriptome = GenomeMap.fit(X[train], np.arange(X.shape[1]), TRANSCRIPTOME_PCS, seed)
        self.panel = GenomeMap.fit(X[train], panel_index, PANEL_PCS, seed)
        frequency = np.nanmean(mutation_matrix[train], axis=0) if mutation_matrix.shape[1] else np.zeros(0)
        frequency = np.nan_to_num(frequency)
        chosen = np.argsort(-frequency)[:MAX_MUTATION_FEATURES]
        self.mutation_index = chosen[frequency[chosen] >= MUTATION_FEATURE_MIN_FREQUENCY]
        self.mutation_genes = [mutation_genes[i] for i in self.mutation_index]
        self.mutation_mean = frequency[self.mutation_index]
        self.mutation_std = np.maximum(np.sqrt(self.mutation_mean * (1 - self.mutation_mean)), 1e-3)

    def design(self, rows: np.ndarray, feature_set: str) -> np.ndarray:
        parts = [self.clinical.transform(self.clinical_values[rows], self.clinical_columns)]
        if feature_set == "atlas_panel":
            parts.append(self.panel.transform(self.X[rows]))
        elif feature_set.startswith("transcriptome"):
            parts.append(self.transcriptome.transform(self.X[rows]))
        if feature_set == "transcriptome_mutations" and len(self.mutation_index):
            raw = self.mutation_matrix[rows][:, self.mutation_index]
            parts.append((np.where(np.isnan(raw), self.mutation_mean, raw) - self.mutation_mean) / self.mutation_std)
        return np.hstack(parts)

    def penalty(self, design_columns: int, genomic_penalty: float) -> np.ndarray:
        penalty = np.full(design_columns, genomic_penalty)
        penalty[:len(self.clinical.columns)] = CLINICAL_PENALTY
        return penalty


def _candidates() -> List[Tuple[str, float]]:
    return [("clinical", 0.0)] + [(name, value) for name in FEATURE_SETS[1:] for value in GENOMIC_PENALTIES]


def _select(X, clinical_values, columns, mutations, mutation_genes, panel_index, time, event, rows, groups, seed):
    """Picks each feature set's penalty, and the best set overall, by cross-validation inside rows."""
    inner = _group_folds(event[rows], groups[rows], INNER_FOLDS, seed)
    scores = {candidate: np.full(len(rows), np.nan) for candidate in _candidates()}
    for part in range(INNER_FOLDS):
        fit_rows, score_rows = rows[inner != part], rows[inner == part]
        if len(score_rows) == 0 or event[fit_rows].sum() < 5:
            continue
        features = _FoldFeatures(X, clinical_values, columns, mutations, mutation_genes, panel_index, fit_rows, seed)
        for candidate in scores:
            design = features.design(fit_rows, candidate[0])
            beta = cox_fit(design, time[fit_rows], event[fit_rows], features.penalty(design.shape[1], candidate[1]))
            scores[candidate][inner == part] = features.design(score_rows, candidate[0]) @ beta
    results = {}
    for candidate, risk in scores.items():
        ok = ~np.isnan(risk)
        results[candidate] = concordance(time[rows][ok], event[rows][ok], risk[ok], inner[ok])
    per_set = {name: max((c for c in results if c[0] == name), key=lambda c: results[c]) for name in FEATURE_SETS}
    return per_set, max(per_set.values(), key=lambda c: results[c]), results


def train_outcome_model(cancer: CancerType, expression, tumors: List[int], clinical: pd.DataFrame, outcomes: pd.DataFrame,
                        mutation_table: pd.DataFrame, panel_index: np.ndarray, seed: int) -> Dict:
    endpoint, endpoint_time = cancer.endpoint, f"{cancer.endpoint}.time"
    records = outcomes[outcomes["cancer"] == cancer.code].set_index("patient")
    barcodes = [expression.samples[i] for i in tumors]
    patients = [patient_of(b) for b in barcodes]
    event = pd.to_numeric(records[endpoint], errors="coerce").reindex(patients).values
    time = pd.to_numeric(records[endpoint_time], errors="coerce").reindex(patients).values
    usable = np.where(~np.isnan(event) & ~np.isnan(time) & (time > 0))[0]
    n_events = int(np.nansum(event[usable]))
    if n_events < MIN_EVENTS:
        return {"status": "refused", "endpoint": endpoint, "n_patients": int(len(usable)), "n_events": n_events,
                "reason": f"Only {n_events} {endpoint} events are available; at least {MIN_EVENTS} are required."}

    rows = np.array(tumors)[usable]
    X = expression.values[rows]
    barcodes = [barcodes[i] for i in usable]
    patients = [patients[i] for i in usable]
    time, event = time[usable].astype(float), event[usable].astype(int)
    columns = clinical.columns.tolist()
    clinical_values = clinical.reindex(patients).values.astype(float)
    mutation_genes = mutation_table.columns.tolist()
    mutations = mutation_table.reindex([b[:15] for b in barcodes]).values.astype(float)

    groups, scheme = _validation_groups(barcodes, np.where(event == 1, 1, 0))
    folds = _group_folds(event, groups, OUTER_FOLDS, seed)
    build = lambda train: _FoldFeatures(X, clinical_values, columns, mutations, mutation_genes, panel_index, train, seed)

    oof = {name: np.full(len(time), np.nan) for name in FEATURE_SETS}
    oof_specialist = np.full(len(time), np.nan)
    selected_counts: Dict[str, int] = {}
    for fold in range(OUTER_FOLDS):
        train, test = np.where(folds != fold)[0], np.where(folds == fold)[0]
        if len(test) == 0 or event[train].sum() < 5:
            continue
        per_set, best, _ = _select(X, clinical_values, columns, mutations, mutation_genes, panel_index, time, event, train, groups, seed)
        selected_counts[best[0]] = selected_counts.get(best[0], 0) + 1
        features = build(train)
        for name, candidate in per_set.items():
            design = features.design(train, name)
            beta = cox_fit(design, time[train], event[train], features.penalty(design.shape[1], candidate[1]))
            risk = features.design(test, name) @ beta
            oof[name][test] = risk
            if candidate == best:
                oof_specialist[test] = risk

    scored = ~np.isnan(oof_specialist)
    t_s, e_s, f_s = time[scored], event[scored], folds[scored]
    per_set_c = {name: concordance(t_s, e_s, oof[name][scored], f_s) for name in FEATURE_SETS}
    specialist_c = concordance(t_s, e_s, oof_specialist[scored], f_s)
    paired = paired_concordance_bootstrap(t_s, e_s, oof_specialist[scored], oof["clinical"][scored], f_s, seed)
    adds_value = paired["delta_ci95"][0] > 0

    # Without a demonstrated gain over clinical variables, the clinical model is what gets used.
    all_rows = np.arange(len(time))
    per_set, best, scores_by_candidate = _select(X, clinical_values, columns, mutations, mutation_genes, panel_index, time, event, all_rows, groups, seed)
    features = build(all_rows)

    def export(candidate: Tuple[str, float]) -> Dict:
        """Writes a fit as plain coefficients, so scoring never needs the fitted components."""
        design = features.design(all_rows, candidate[0])
        beta = cox_fit(design, time, event, features.penalty(design.shape[1], candidate[1]))
        n_clinical = len(features.clinical.columns)
        exported = {
            "feature_set": candidate[0],
            "clinical_columns": features.clinical.columns, "clinical_median": features.clinical.median,
            "clinical_std": features.clinical.std, "clinical_beta": beta[:n_clinical],
        }
        position = n_clinical
        if candidate[0] != "clinical":
            genome = features.panel if candidate[0] == "atlas_panel" else features.transcriptome
            k = genome.components.shape[0]
            weights = genome.gene_weights(beta[position:position + k])
            position += k
            exported.update({"gene_index": genome.gene_index, "gene_mean": genome.mean, "gene_std": genome.std,
                             "gene_weights": weights.astype(np.float32)})
            top = np.argsort(-np.abs(weights))[:25]
            exported["top_genes"] = [{"gene": expression.genes[genome.gene_index[i]], "weight": float(weights[i])} for i in top]
        if candidate[0] == "transcriptome_mutations" and len(features.mutation_index):
            exported.update({"mutation_genes": features.mutation_genes, "mutation_mean": features.mutation_mean,
                             "mutation_std": features.mutation_std, "mutation_beta": beta[position:]})
        return exported

    # External validation tests the best genomic model even where training did not put it in use.
    genomic = max((per_set[name] for name in FEATURE_SETS[1:]), key=lambda c: scores_by_candidate[c])
    clinical_model = export(("clinical", 0.0))
    genomic_model = export(best if best[0] != "clinical" else genomic)
    model = genomic_model if adds_value and best[0] != "clinical" else clinical_model

    reference = oof_specialist if adds_value else oof["clinical"]
    order = np.argsort(reference[scored])
    examples = []
    for label, i in (("Lower risk", order[len(order) // 10]), ("Higher risk", order[-len(order) // 10])):
        index = np.where(scored)[0][i]
        examples.append({"barcode": barcodes[index], "label": label, "percentile": float(100 * np.mean(reference[scored] <= reference[index])),
                         "eventObserved": bool(event[index]), "days": float(time[index])})

    return {
        "status": "trained",
        "validation_scheme": scheme,
        "endpoint": endpoint,
        "adds_to_clinical": bool(adds_value),
        "metrics": {
            "n_patients": int(len(time)), "n_events": int(event.sum()), "n_scored": int(scored.sum()), "clinical_variables": columns,
            "concordance_specialist": specialist_c,
            "concordance_by_features": per_set_c,
            "specialist_ci95": paired["a_ci95"], "clinical_ci95": paired["b_ci95"],
            "gain_over_clinical": specialist_c - per_set_c["clinical"],
            "gain_ci95": paired["delta_ci95"], "p_no_gain": paired["p_no_gain"],
            "feature_sets_chosen_in_folds": selected_counts,
        },
        "model": model,
        "clinical_model": clinical_model,
        "genomic_model": genomic_model,
        "risk_reference": np.sort(reference[scored]).astype(np.float32),
        "held_out_examples": examples,
    }


def _mutation_feature_table(cancer: CancerType, mutations: pd.DataFrame, oncokb: Dict[str, str]) -> pd.DataFrame:
    """Protein-changing status by sequenced sample for known cancer genes. Unsequenced samples become NaN later."""
    protein_changing = mutations[mutations["protein_changing"] & mutations["gene"].isin(oncokb)]
    table = pd.crosstab(protein_changing["sample"], protein_changing["gene"]).clip(upper=1)
    return table.reindex(sorted(mutations["sample"].unique())).fillna(0.0)


def build_gene_table(cancer: CancerType, expression, tumors: List[int], normals: List[int], outcomes: pd.DataFrame,
                     mutations: pd.DataFrame, copy_number: pd.DataFrame, atlas: pd.DataFrame, oncokb: Dict[str, str]) -> pd.DataFrame:
    genes = sorted(set(expression.genes) | set(mutations["gene"]) | set(copy_number.index))
    table = pd.DataFrame(index=pd.Index(genes, name="gene"))
    table["oncokb_role"] = pd.Series(oncokb).reindex(table.index)

    per_sample = mutations[mutations["protein_changing"]].groupby("sample").size()
    regular = set(mutations["sample"]) - set(per_sample[per_sample > HYPERMUTATOR_LIMIT].index)
    usable = mutations[mutations["sample"].isin(regular)]
    protein = usable[usable["protein_changing"]]
    table["mutated_samples"] = protein.groupby("gene")["sample"].nunique().reindex(table.index).fillna(0).astype(int)
    table["mutation_frequency"] = table["mutated_samples"] / max(1, len(regular))

    # A selected gene gains protein-changing mutations faster than its silent mutations predict.
    # This corrects for gene length and mutation burden, which frequency alone does not.
    changing = protein.groupby("gene").size().reindex(table.index).fillna(0).astype(int)
    silent = usable[~usable["protein_changing"]].groupby("gene").size().reindex(table.index).fillna(0).astype(int)
    background = float(len(protein)) / max(1.0, float(len(usable)))
    selection = np.full(len(table), np.nan)
    for i, (k, s) in enumerate(zip(changing.values, silent.values)):
        if k >= 3:
            selection[i] = binomtest(int(k), int(k + s), background, alternative="greater").pvalue
    table["selection_ratio"] = ((changing + 0.5) / (silent + 0.5)) / (background / max(1e-6, 1 - background))
    table["selection_fdr"] = benjamini_hochberg(selection)

    # Oncogenes are often activated at one recurrent residue, which the silent-ratio test can miss.
    located = protein.dropna(subset=["residue"])
    by_residue = located.groupby(["gene", "residue"])["sample"].nunique().rename("samples").reset_index()
    peak = by_residue.sort_values("samples").drop_duplicates("gene", keep="last").set_index("gene")
    table["hotspot_samples"] = peak["samples"].reindex(table.index).fillna(0).astype(int)
    table["hotspot_residue"] = peak["residue"].reindex(table.index)

    table["amplified_frequency"] = (copy_number == 2).mean(axis=1).reindex(table.index)
    table["deep_deleted_frequency"] = (copy_number == -2).mean(axis=1).reindex(table.index)

    X_tumor = expression.values[tumors]
    expression_genes = pd.Index(expression.genes)
    table["tumor_mean_log2"] = pd.Series(X_tumor.mean(axis=0), index=expression_genes).reindex(table.index)

    # A copy change only counts when it moves the gene's own expression, which filters many
    # neighbours carried along inside a large amplified or deleted region.
    tumor_index = {expression.samples[i]: i for i in tumors}
    shared = [sample for sample in copy_number.columns if sample in tumor_index]
    table["copy_expression_correlation"] = np.nan
    if len(shared) >= MIN_NORMALS:
        gene_position = {gene: i for i, gene in enumerate(expression.genes)}
        known = [gene for gene in oncokb if gene in gene_position and gene in copy_number.index]
        calls = copy_number.loc[known, shared].values.astype(float)
        values = expression.values[[tumor_index[s] for s in shared]][:, [gene_position[g] for g in known]].T
        with np.errstate(divide="ignore", invalid="ignore"):
            table.loc[known, "copy_expression_correlation"] = [
                np.corrcoef(c, v)[0, 1] if c.std() > 0 and v.std() > 0 else np.nan for c, v in zip(calls, values)]
    if len(normals) >= MIN_NORMALS:
        X_normal = expression.values[normals]
        tumor_by_patient = {patient_of(expression.samples[i]): i for i in tumors}
        pairs = [(tumor_by_patient[patient_of(expression.samples[i])], i) for i in normals
                 if patient_of(expression.samples[i]) in tumor_by_patient]
        if len(pairs) >= MIN_NORMALS:
            a, b = expression.values[[p[0] for p in pairs]], expression.values[[p[1] for p in pairs]]
            difference, p_values = (a - b).mean(axis=0), ttest_rel(a, b, axis=0, nan_policy="omit").pvalue
        else:
            difference = X_tumor.mean(axis=0) - X_normal.mean(axis=0)
            p_values = ttest_ind(X_tumor, X_normal, axis=0, equal_var=False, nan_policy="omit").pvalue
        table["tumor_vs_normal_log2fc"] = pd.Series(difference, index=expression_genes).reindex(table.index)
        table["tumor_vs_normal_fdr"] = pd.Series(benjamini_hochberg(np.asarray(p_values)), index=expression_genes).reindex(table.index)
    else:
        table["tumor_vs_normal_log2fc"] = np.nan
        table["tumor_vs_normal_fdr"] = np.nan

    records = outcomes[outcomes["cancer"] == cancer.code].set_index("patient")
    patients = [patient_of(expression.samples[i]) for i in tumors]
    event = pd.to_numeric(records[cancer.endpoint], errors="coerce").reindex(patients).values
    time = pd.to_numeric(records[f"{cancer.endpoint}.time"], errors="coerce").reindex(patients).values
    keep = ~np.isnan(event) & ~np.isnan(time) & (time > 0)
    if np.nansum(event[keep]) >= MIN_EVENTS:
        z_values = X_tumor[keep]
        z_values = (z_values - z_values.mean(axis=0)) / np.maximum(z_values.std(axis=0), 0.1)
        z = cox_score_z(z_values, time[keep], event[keep].astype(int))
        table["outcome_z"] = pd.Series(z, index=expression_genes).reindex(table.index)
        table["outcome_fdr"] = pd.Series(benjamini_hochberg(2 * norm.sf(np.abs(z))), index=expression_genes).reindex(table.index)
    else:
        table["outcome_z"] = np.nan
        table["outcome_fdr"] = np.nan

    for column in ("fda_target", "potential_target", "membrane", "secreted"):
        table[column] = atlas[column].reindex(table.index).eq(True)
    table["ihc_reliability"] = atlas["ihc_reliability"].reindex(table.index)
    table["location"] = atlas["location"].reindex(table.index)
    table["vital_tissues_with_protein"] = atlas["vital_tissues_with_protein"].reindex(table.index)
    table["atlas_tcga_prognostic"] = atlas[f"tcga_{cancer.code}"].reindex(table.index) if f"tcga_{cancer.code}" in atlas else None
    table["atlas_validation_prognostic"] = atlas[f"validation_{cancer.code}"].reindex(table.index) if f"validation_{cancer.code}" in atlas else None

    role = table["oncokb_role"].fillna("")
    mutation_evidence = (table["mutation_frequency"] >= DRIVER_MIN_MUTATION_FREQUENCY) & (table["selection_fdr"] < SELECTION_FDR)
    copy_tracks = table["copy_expression_correlation"] >= COPY_EXPRESSION_MIN_CORRELATION
    amplified = (table["amplified_frequency"] >= DRIVER_MIN_COPY_FREQUENCY) & role.str.contains("ONCOGENE") & copy_tracks
    deleted = (table["deep_deleted_frequency"] >= DRIVER_MIN_COPY_FREQUENCY) & role.str.contains("TSG") & copy_tracks
    hotspot = ((table["hotspot_samples"] >= HOTSPOT_MIN_SAMPLES)
               & (table["hotspot_samples"] / max(1, len(regular)) >= HOTSPOT_MIN_FREQUENCY)
               & (table["hotspot_samples"] >= HOTSPOT_MIN_SHARE * table["mutated_samples"]))
    table["known_driver_candidate"] = (role != "") & (mutation_evidence | hotspot | amplified | deleted)
    evidence = pd.DataFrame({"selection": mutation_evidence, "hotspot": hotspot, "amplified": amplified, "deleted": deleted})
    table["driver_evidence"] = [", ".join(name for name, present in row.items() if present) for row in evidence.to_dict(orient="records")]
    table["novel_selected_candidate"] = (role == "") & mutation_evidence
    table["surface_target_candidate"] = (
        (table["fda_target"] | table["potential_target"]) & (table["membrane"] | table["secreted"])
        & (table["tumor_vs_normal_log2fc"] >= TARGET_MIN_LOG2_FC) & (table["tumor_vs_normal_fdr"] < TARGET_FDR))
    return table


def _table_rows(frame: pd.DataFrame) -> List[Dict]:
    rows = frame.reset_index().astype(object).where(frame.reset_index().notna(), None)
    return rows.to_dict(orient="records")


def summarize_targets(table: pd.DataFrame, limit: int = 25) -> Dict:
    drivers = table[table["known_driver_candidate"]].sort_values("mutation_frequency", ascending=False)
    novel = table[table["novel_selected_candidate"]].sort_values("selection_ratio", ascending=False)
    surface = table[table["surface_target_candidate"]].sort_values(
        ["vital_tissues_with_protein", "tumor_vs_normal_log2fc"], ascending=[True, False])
    return {"counts": {"genes_profiled": int(len(table)), "known_driver_candidates": int(len(drivers)),
                       "novel_selected_candidates": int(len(novel)), "surface_target_candidates": int(len(surface))},
            "known_drivers": _table_rows(drivers.head(limit)),
            "novel_selected": _table_rows(novel.head(limit)),
            "surface_targets": _table_rows(surface.head(limit))}


def restrict_to_genes(expression: ExpressionMatrix, genes: Set[str]) -> ExpressionMatrix:
    keep = [i for i, gene in enumerate(expression.genes) if gene in genes]
    return ExpressionMatrix([expression.genes[i] for i in keep], expression.samples, expression.values[:, keep])


def panel_positions(cancer: CancerType, expression: ExpressionMatrix, atlas: pd.DataFrame) -> np.ndarray:
    panel_genes = atlas_panel(cancer, atlas)
    return np.array([i for i, gene in enumerate(expression.genes) if gene in panel_genes])


def specialist_path(code: str, directory: Path = SPECIALIST_DIR) -> Path:
    return directory / f"{code}.joblib"


def gene_table_path(code: str, directory: Path = SPECIALIST_DIR) -> Path:
    return directory / f"{code}_genes.csv.gz"


def summary_path(code: str, directory: Path = SPECIALIST_DIR) -> Path:
    return directory / f"{code}_summary.json"


def _json_value(value):
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"Not JSON serializable: {type(value)}")


def _finite(value):
    """Replaces NaN and infinity, which are not valid JSON."""
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    if isinstance(value, (float, np.floating)):
        return float(value) if np.isfinite(value) else None
    return value


def public_summary(artifact: Dict) -> Dict:
    """Everything the API shows about a specialist, without its numeric arrays."""
    hidden = {"model", "clinical_model", "genomic_model", "risk_reference"}
    summary = {k: artifact[k] for k in ("code", "name", "trained_at", "git_commit", "seed", "n_tumor_samples",
                                        "n_normal_samples", "atlas_matched_gene_fraction", "n_mutation_samples",
                                        "mutation_source", "targets")}
    summary["tumor_vs_normal"] = {k: v for k, v in artifact["tumor_vs_normal"].items() if k not in hidden}
    summary["outcome"] = {k: v for k, v in artifact["outcome"].items() if k not in hidden}
    summary["outcome"]["feature_set_used"] = artifact["outcome"].get("model", {}).get("feature_set")
    summary["outcome"]["top_genes"] = artifact["outcome"].get("model", {}).get("top_genes")
    return _finite(summary)


def train_cancer(code: str, seed: int = 42, progress: Progress = None, directory: Path = SPECIALIST_DIR) -> Dict:
    cancer = get_cancer(code)
    _say(progress, f"{code}: loading genomic data")
    outcomes, all_mutations, atlas, oncokb = _shared_sources()
    full_expression = load_expression(code)
    robust = load_robust_genes(directory)
    # Models use genes that agree across pipelines. The gene table still reports every gene.
    expression = restrict_to_genes(full_expression, robust) if robust else full_expression
    clinical = clinical_table(cancer, outcomes)
    copy_number = load_copy_number(code)

    tumors = _select_primary_tumors(cancer, expression.samples)
    normals = [i for i, b in enumerate(expression.samples) if sample_type(b) == NORMAL_TISSUE_CODE]
    cohort_patients = set(outcomes.loc[outcomes["cancer"] == code, "patient"])
    mutations = all_mutations[all_mutations["sample"].str[:12].isin(cohort_patients)]

    panel_index = panel_positions(cancer, expression, atlas)
    atlas_matched = float(np.mean([gene in atlas.index for gene in expression.genes]))

    _say(progress, f"{code}: training tumor vs normal model")
    tissue = train_tumor_vs_normal(cancer, expression, tumors, normals, clinical, panel_index, seed)
    tissue["normal_source"] = "TCGA"
    if tissue["status"] == "refused":
        from backend.python.compute.tumor_intelligence.gtex_models import GTEX_TISSUES, gtex_approved, train_with_gtex

        if code not in GTEX_TISSUES:
            tissue["reason"] += " GTEx has no tissue matching where this cancer arises."
        elif gtex_approved(directory):
            _say(progress, f"{code}: training tumor vs normal model with GTEx normal tissue")
            tissue = train_with_gtex(cancer, expression, tumors, clinical, panel_index, seed, GTEX_TISSUES[code])
        else:
            tissue["reason"] += (" GTEx healthy tissue was tested as a substitute and failed: models trained on it called most real "
                                 "normal samples tumor, so it was not used.")
    _say(progress, f"{code}: training outcome model")
    feature_table = _mutation_feature_table(cancer, mutations, oncokb)
    outcome = train_outcome_model(cancer, expression, tumors, clinical, outcomes, feature_table, panel_index, seed)
    _say(progress, f"{code}: building gene table")
    table = build_gene_table(cancer, full_expression, tumors, normals, outcomes, mutations, copy_number, atlas, oncokb)

    # The familiarity limit uses residuals from fits that excluded each sample's site.
    rows = np.array(tumors + normals)
    X = expression.values[rows]
    folds = _group_folds(np.zeros(len(rows), dtype=int), np.array([site_of(expression.samples[i]) for i in rows]), OUTER_FOLDS, seed) \
        if len({site_of(expression.samples[i]) for i in rows}) >= OUTER_FOLDS \
        else _group_folds(np.zeros(len(rows), dtype=int), np.array([patient_of(expression.samples[i]) for i in rows]), OUTER_FOLDS, seed)
    residuals = np.full(len(rows), np.nan)
    all_genes = np.arange(X.shape[1])
    for fold in range(OUTER_FOLDS):
        test = folds == fold
        if test.any():
            residuals[test] = GenomeMap.fit(X[~test], all_genes, REFERENCE_PCS, seed).residual(X[test])
    reference = GenomeMap.fit(X, all_genes, REFERENCE_PCS, seed)

    artifact = {
        "code": code, "name": cancer.name,
        "trained_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "git_commit": git_commit(), "seed": seed, "sklearn_version": sklearn.__version__,
        "genes": expression.genes,
        "n_tumor_samples": int(len(tumors)), "n_normal_samples": int(len(normals)),
        "atlas_matched_gene_fraction": atlas_matched,
        "n_mutation_samples": int(mutations["sample"].nunique()),
        "mutation_source": "TCGA WUSTL calls" if code == "LAML" else "MC3",
        "tumor_vs_normal": tissue, "outcome": outcome,
        "targets": summarize_targets(table),
        "reference": {"map": reference, "limit": reject_rate_quantile(residuals[~np.isnan(residuals)])},
    }
    directory.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, specialist_path(code, directory), compress=3)
    table.to_csv(gene_table_path(code, directory), compression="gzip")
    summary_path(code, directory).write_text(json.dumps(public_summary(artifact), allow_nan=False, default=_json_value), encoding="utf-8")
    _say(progress, f"{code}: finished")
    return artifact
