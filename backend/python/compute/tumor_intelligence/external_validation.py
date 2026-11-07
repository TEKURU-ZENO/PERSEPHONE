"""
backend/python/compute/tumor_intelligence/external_validation.py

Tests locked specialists on cohorts from outside TCGA.

Nothing here refits a model or looks at external labels to adjust anything. The conversion between
RNA-seq pipelines (the "bridge") is learned only from TCGA samples processed by both pipelines, and
the success criteria below are fixed before any external sample is scored.
"""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.metrics import roc_auc_score

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS
from backend.python.compute.tumor_intelligence.cancer_models import concordance, paired_concordance_bootstrap
from backend.python.compute.tumor_intelligence.cancer_trainer import SPECIALIST_DIR, specialist_path
from backend.python.compute.tumor_intelligence.datasets import DATA_DIR
from backend.python.compute.tumor_intelligence.genomic_data import (
    ensure_source,
    load_expression,
    parse_grade,
    parse_stage,
)
from backend.python.compute.tumor_intelligence.malignancy_model import _call, bootstrap_ci

# Success criteria, fixed before the first external run.
TISSUE_MIN_AUROC = 0.95
TISSUE_MIN_SENSITIVITY = 0.90
TISSUE_MIN_SPECIFICITY = 0.90
TYPE_CHECK_MAX_FALSE_REFUSAL = 0.10
OUTCOME_MIN_EVENTS = 20
MIN_NORMALS_FOR_AUROC = 10

BRIDGE_HOLDOUT = 0.2
MIN_SLOPE, MAX_SLOPE = 0.25, 2.0
MIN_BRIDGE_VARIANCE = 1e-3
READ_CHUNK_ROWS = 2000
DAYS_PER_YEAR = 365.25
AGE_DAYS_THRESHOLD = 150

Progress = Optional[Callable[[str], None]]


def bridge_path(directory: Path = SPECIALIST_DIR) -> Path:
    return directory / "star_bridge.joblib"


def external_status_path(directory: Path = SPECIALIST_DIR) -> Path:
    return directory / "external_status.json"


def condense_cancer(result: Dict) -> Dict:
    """The per-cancer facts the app shows from one external analysis."""
    tissue, outcome, check = result["tumor_vs_normal"], result["outcome"], result["type_check"]
    return {
        "projects": result["projects"], "nSamples": result["n_samples"],
        "tissue": {key: tissue.get(key) for key in ("status", "n_tumor", "n_normal", "auroc", "tumor_called_tumor", "normal_called_normal", "meets_criteria")},
        "outcome": {"status": outcome["status"], "replicated": outcome.get("replicated"), "inUse": outcome.get("adds_to_clinical_in_training"),
                    "gain": outcome["concordance_genomic"] - outcome["concordance_clinical"] if outcome["status"] == "tested" else None,
                    "gainCi95": outcome.get("gain_ci95")},
        "typeCheck": {"correctTopChoice": check["correct_top_choice"], "ownSamplesRefused": check["own_samples_refused"], "meetsCriteria": check["meets_criteria"]},
        "familiarityRefused": result["familiarity_refused"],
    }


def external_predictions_path(directory: Path = SPECIALIST_DIR) -> Path:
    return directory / "external_validation.joblib"


def gene_symbol_map(probe_map: pd.DataFrame, genes: List[str], atlas_synonyms: Dict[str, str]) -> Dict[str, List[str]]:
    """Returns {model gene: [source row ids]}. Older symbols are resolved through Atlas synonyms."""
    by_symbol: Dict[str, List[str]] = {}
    for row_id, symbol in zip(probe_map["id"], probe_map["gene"]):
        by_symbol.setdefault(str(symbol), []).append(str(row_id))
    mapping = {}
    for gene in genes:
        if gene in by_symbol:
            mapping[gene] = by_symbol[gene]
        elif gene in atlas_synonyms and atlas_synonyms[gene] in by_symbol:
            mapping[gene] = by_symbol[atlas_synonyms[gene]]
    return mapping


def atlas_synonyms(data_dir: Path = DATA_DIR) -> Dict[str, str]:
    """{old symbol: current symbol} from the Atlas, skipping aliases that two genes share."""
    import zipfile

    with zipfile.ZipFile(ensure_source("hpa_genes", data_dir)) as archive:
        with archive.open(archive.namelist()[0]) as handle:
            genes = pd.read_csv(handle, sep="\t", usecols=["Gene", "Gene synonym"], low_memory=False)
    seen: Dict[str, Optional[str]] = {}
    for symbol, synonyms in zip(genes["Gene"], genes["Gene synonym"]):
        if isinstance(synonyms, str):
            for alias in re.split(r",\s*", synonyms):
                seen[alias] = None if alias in seen else symbol
    return {alias: symbol for alias, symbol in seen.items() if symbol}


def read_tpm_matrix(path: Path, wanted_rows: set, sample_filter: Optional[Callable[[List[str]], List[int]]] = None) -> Tuple[List[str], pd.DataFrame]:
    """Reads a gene by sample matrix without holding unwanted genes or samples in memory."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")[1:]
    keep = list(range(len(header))) if sample_filter is None else sample_filter(header)
    columns = [0] + [i + 1 for i in keep]
    names = [header[i] for i in keep]
    frames = []
    reader = pd.read_csv(path, sep="\t", usecols=columns, index_col=0, chunksize=READ_CHUNK_ROWS,
                         dtype={header[i]: np.float32 for i in keep})
    for chunk in reader:
        chosen = chunk[chunk.index.isin(wanted_rows)]
        if len(chosen):
            frames.append(chosen)
    return names, pd.concat(frames)


def to_gene_matrix(frame: pd.DataFrame, genes: List[str], mapping: Dict[str, List[str]]) -> np.ndarray:
    """Samples by model genes. NaN marks genes the source lacks. Repeated ids keep the most expressed."""
    means = frame.mean(axis=1)
    values = np.full((frame.shape[1], len(genes)), np.nan, dtype=np.float32)
    for index, gene in enumerate(genes):
        rows = [row for row in mapping.get(gene, []) if row in means.index]
        if rows:
            values[:, index] = frame.loc[max(rows, key=lambda row: means[row])].values
    return values


@dataclass
class Bridge:
    """Per-gene line from log2(TPM + 1) in the source pipeline to the TCGA scale the models use."""
    genes: List[str]
    intercept: np.ndarray
    slope: np.ndarray
    available: np.ndarray
    quality: Dict
    # Agreement between pipelines per gene, on TCGA samples held out from the fit.
    gene_r: Optional[np.ndarray] = None

    def apply(self, values: np.ndarray, fill: np.ndarray) -> np.ndarray:
        """Genes that cannot be converted take the model's training mean, which adds no signal."""
        bridged = self.intercept + self.slope * values
        bridged = np.where(np.isnan(values) | ~self.available, fill, bridged)
        return np.maximum(bridged, 0.0).astype(np.float32)


class _BridgeStats:
    def __init__(self, n_genes: int):
        self.n = np.zeros(n_genes)
        self.sx = np.zeros(n_genes)
        self.sy = np.zeros(n_genes)
        self.sxx = np.zeros(n_genes)
        self.sxy = np.zeros(n_genes)
        self.syy = np.zeros(n_genes)

    def update(self, x: np.ndarray, y: np.ndarray) -> None:
        valid = ~np.isnan(x)
        x0, y0 = np.where(valid, x, 0.0).astype(np.float64), np.where(valid, y, 0.0).astype(np.float64)
        self.n += valid.sum(axis=0)
        self.sx += x0.sum(axis=0)
        self.sy += y0.sum(axis=0)
        self.sxx += (x0 * x0).sum(axis=0)
        self.sxy += (x0 * y0).sum(axis=0)
        self.syy += (y0 * y0).sum(axis=0)

    def correlation(self) -> np.ndarray:
        n = np.maximum(self.n, 1.0)
        cov = self.sxy / n - (self.sx / n) * (self.sy / n)
        var_x, var_y = self.sxx / n - (self.sx / n) ** 2, self.syy / n - (self.sy / n) ** 2
        return np.divide(cov, np.sqrt(var_x * var_y), out=np.zeros_like(n), where=(var_x > MIN_BRIDGE_VARIANCE) & (var_y > MIN_BRIDGE_VARIANCE))

    def line(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        n = np.maximum(self.n, 1.0)
        variance = self.sxx / n - (self.sx / n) ** 2
        covariance = self.sxy / n - (self.sx / n) * (self.sy / n)
        available = (self.n > 0) & (variance > MIN_BRIDGE_VARIANCE)
        slope = np.clip(np.divide(covariance, variance, out=np.ones_like(n), where=variance > MIN_BRIDGE_VARIANCE), MIN_SLOPE, MAX_SLOPE)
        return self.sy / n - slope * self.sx / n, slope, available


def fit_star_bridge(progress: Progress = None, seed: int = 42, directory: Path = SPECIALIST_DIR) -> Bridge:
    """Fits on TCGA samples seen by both pipelines. A fifth of each cancer's samples only scores the fit."""
    probe = pd.read_csv(ensure_source("gdc_probemap"), sep="\t")
    genes = load_expression(sorted(CANCERS)[0]).genes
    mapping = gene_symbol_map(probe, genes, atlas_synonyms())
    wanted = {row for rows in mapping.values() for row in rows}
    stats = _BridgeStats(len(genes))
    holdout = _BridgeStats(len(genes))
    held_out: List[Tuple[np.ndarray, np.ndarray]] = []
    rng = np.random.default_rng(seed)
    for code in sorted(CANCERS):
        if progress:
            progress(f"Pipeline bridge: {code}")
        expression = load_expression(code)
        position = {gene: i for i, gene in enumerate(expression.genes)}
        reference_rows = {barcode: i for i, barcode in enumerate(expression.samples)}
        names, frame = read_tpm_matrix(ensure_source(f"star_{code}"), wanted,
                                       lambda header: [i for i, h in enumerate(header) if h[:15] in reference_rows])
        x = to_gene_matrix(frame, genes, mapping)
        columns = [position[g] for g in genes]
        y = expression.values[[reference_rows[n[:15]] for n in names]][:, columns]
        hold = rng.random(len(names)) < BRIDGE_HOLDOUT
        stats.update(x[~hold], y[~hold])
        if hold.any():
            holdout.update(x[hold], y[hold])
            held_out.append((x[hold], y[hold]))
    intercept, slope, available = stats.line()
    correlations = []
    for x, y in held_out:
        predicted = intercept + slope * x
        for row in range(len(x)):
            usable = available & ~np.isnan(x[row])
            correlations.append(spearmanr(predicted[row][usable], y[row][usable]).statistic)
    bridge = Bridge(genes, intercept.astype(np.float32), slope.astype(np.float32), available, {
        "genes_total": int(len(genes)), "genes_converted": int(available.sum()),
        "held_out_samples": int(len(correlations)), "held_out_median_spearman": float(np.median(correlations)),
        "held_out_p05_spearman": float(np.percentile(correlations, 5)),
    }, holdout.correlation().astype(np.float32))
    directory.mkdir(parents=True, exist_ok=True)
    joblib.dump(bridge, bridge_path(directory), compress=3)
    return bridge


def _cptac3_type(site: str, diagnosis: str) -> Optional[str]:
    rules = {
        ("Bronchus and lung", "Adenocarcinoma, NOS"): "LUAD",
        ("Bronchus and lung", "Squamous cell carcinoma, NOS"): "LUSC",
        ("Kidney", "Renal cell carcinoma, NOS"): "KIRC",
        ("Uterus, NOS", "Endometrioid adenocarcinoma, NOS"): "UCEC",
        ("Brain", "Glioblastoma"): "GBM",
        ("Brain", "Gliosarcoma"): "GBM",
        ("Pancreas", "Infiltrating duct carcinoma, NOS"): "PAAD",
        ("Other and ill-defined sites", "Squamous cell carcinoma, NOS"): "HNSC",
    }
    return rules.get((site, diagnosis))


def _cptac2_type(site: str, diagnosis: str) -> Optional[str]:
    if site == "Breast" and "carcinoma" in str(diagnosis).lower():
        return "BRCA"
    if site == "Colon":
        return "COAD"
    if "Serous" in str(diagnosis):
        return "OV"
    return None


def _beataml_type(site: str, diagnosis: str) -> Optional[str]:
    text = str(diagnosis).lower()
    if "acute" in text and "leuk" in text and "lymph" not in text and "mixed" not in text:
        return "LAML"
    return None


EXTERNAL_RULES: Dict[str, Callable[[str, str], Optional[str]]] = {
    "CPTAC-3": _cptac3_type,
    "CPTAC-2": _cptac2_type,
    "BEATAML1.0-COHORT": _beataml_type,
    "CGCI-HTMCP-CC": lambda site, diagnosis: "CESC",
    "APOLLO-LUAD": lambda site, diagnosis: "LUAD",
}
PRIMARY_SAMPLE_TYPES = {"Primary Tumor", "Primary Blood Derived Cancer - Bone Marrow", "Primary Blood Derived Cancer - Peripheral Blood"}
NORMAL_SAMPLE_TYPE = "Solid Tissue Normal"


def _age_years(row: pd.DataFrame) -> pd.Series:
    """Age may be in days or already in years, depending on the project."""
    diagnosed = pd.to_numeric(row.get("age_at_diagnosis.diagnoses"), errors="coerce") if "age_at_diagnosis.diagnoses" in row else None
    index_age = pd.to_numeric(row.get("age_at_index.demographic"), errors="coerce") if "age_at_index.demographic" in row else None
    age = pd.Series(np.nan, index=row.index, dtype=float)
    if diagnosed is not None:
        age = diagnosed.where(diagnosed <= AGE_DAYS_THRESHOLD, diagnosed / DAYS_PER_YEAR)
    if index_age is not None:
        age = age.fillna(index_age)
    return age


def load_external_cohort(project: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """One row per usable sample: cancer, tissue, patient, clinical values and survival."""
    clinical = pd.read_csv(ensure_source(f"ext_clinical_{project}", data_dir), sep="\t", low_memory=False)
    clinical = clinical.drop_duplicates("sample").set_index("sample")
    rule = EXTERNAL_RULES[project]
    frame = pd.DataFrame(index=clinical.index)
    frame["cancer"] = [rule(s, d) for s, d in zip(clinical["primary_site"], clinical["primary_diagnosis.diagnoses"])]
    sample_kind = clinical["sample_type.samples"]
    frame["tissue"] = np.where(sample_kind.isin(PRIMARY_SAMPLE_TYPES), "TUMOR", np.where(sample_kind == NORMAL_SAMPLE_TYPE, "NORMAL", None))
    frame["project"] = project
    frame["age"] = _age_years(clinical)
    stage = clinical.get("ajcc_pathologic_stage.diagnoses", pd.Series(index=clinical.index, dtype=object)).map(parse_stage)
    figo = clinical.get("figo_stage.diagnoses", pd.Series(index=clinical.index, dtype=object)).map(parse_stage)
    frame["stage"] = figo.where(frame["cancer"].isin(["UCEC", "CESC", "OV"]) & figo.notna(), stage.fillna(figo))
    frame["grade"] = clinical["tumor_grade.diagnoses"].map(parse_grade)
    frame["patient"] = clinical["case_id"] if "case_id" in clinical else clinical.index
    frame["os_time"] = np.nan
    frame["os_event"] = np.nan
    if f"ext_survival_{project}" in _survival_names():
        survival = pd.read_csv(ensure_source(f"ext_survival_{project}", data_dir), sep="\t").drop_duplicates("sample").set_index("sample")
        frame["os_time"] = pd.to_numeric(survival["OS.time"], errors="coerce").reindex(frame.index)
        frame["os_event"] = pd.to_numeric(survival["OS"], errors="coerce").reindex(frame.index)
        frame["patient"] = survival["_PATIENT"].reindex(frame.index).fillna(frame["patient"])
    return frame[frame["cancer"].notna() & frame["tissue"].notna()]


def _survival_names() -> set:
    return {"ext_survival_CPTAC-3", "ext_survival_CGCI-HTMCP-CC", "ext_survival_APOLLO-LUAD"}


def clinical_risk(model: Dict, table: pd.DataFrame) -> np.ndarray:
    values = np.column_stack([pd.to_numeric(table[c], errors="coerce").values if c in table else np.full(len(table), np.nan)
                              for c in model["clinical_columns"]])
    filled = np.where(np.isnan(values), model["clinical_median"], values)
    return ((filled - model["clinical_median"]) / model["clinical_std"]) @ model["clinical_beta"]


def linear_risk(model: Dict, table: pd.DataFrame, X: np.ndarray) -> np.ndarray:
    """Locked Cox risk. Mutations are unavailable here, so they take their training mean and add nothing."""
    risk = clinical_risk(model, table)
    if "gene_weights" in model:
        risk = risk + ((X[:, model["gene_index"]] - model["gene_mean"]) / model["gene_std"]) @ model["gene_weights"]
    return risk


def aligned(bridge: Bridge, raw: np.ndarray, genes: List[str], fill: np.ndarray) -> np.ndarray:
    """Converts raw values and returns the columns a model expects, in its order."""
    position = {gene: i for i, gene in enumerate(bridge.genes)}
    columns = [position[gene] for gene in genes]
    full_fill = np.zeros(len(bridge.genes), dtype=np.float32)
    full_fill[columns] = fill
    return bridge.apply(raw, full_fill)[:, columns]


def type_probability_matrix(router: Dict, X: np.ndarray) -> np.ndarray:
    scores = router["genome"].transform(X) @ router["coef"].T + router["intercept"]
    scores = scores - scores.max(axis=1, keepdims=True)
    return np.exp(scores) / np.exp(scores).sum(axis=1, keepdims=True)


def _tissue_section(specialist: Dict, table: pd.DataFrame, X: np.ndarray, seed: int) -> Dict:
    section = specialist["tumor_vs_normal"]
    n_tumor, n_normal = int((table["tissue"] == "TUMOR").sum()), int((table["tissue"] == "NORMAL").sum())
    if section["status"] != "trained":
        return {"status": "no_model", "n_tumor": n_tumor, "n_normal": n_normal}
    model = section["model"]
    logit = model["intercept"] + ((X - model["mean"]) / model["std"]) @ model["weights"]
    probability = 1.0 / (1.0 + np.exp(-logit))
    calls = _call(probability, model["thresholds"])
    tumor = (table["tissue"] == "TUMOR").values
    result = {
        "status": "tested", "n_tumor": n_tumor, "n_normal": n_normal,
        "decided_fraction": float(np.mean(calls != "INDETERMINATE")),
        "tumor_called_tumor": float(np.mean(calls[tumor] == "MALIGNANT")) if n_tumor else None,
        "tumor_called_normal": float(np.mean(calls[tumor] == "BENIGN")) if n_tumor else None,
        "normal_called_normal": float(np.mean(calls[~tumor] == "BENIGN")) if n_normal else None,
        "normal_called_tumor": float(np.mean(calls[~tumor] == "MALIGNANT")) if n_normal else None,
        "training_auroc": section["metrics"]["auroc"],
        "normal_source": section.get("normal_source", "TCGA"),
        "auroc": None, "auroc_ci95": None, "meets_criteria": None,
    }
    if n_tumor and n_normal >= MIN_NORMALS_FOR_AUROC:
        result["auroc"] = float(roc_auc_score(tumor, probability))
        result["auroc_ci95"] = bootstrap_ci(tumor.astype(int), probability, roc_auc_score, seed, n_boot=500)
        result["meets_criteria"] = bool(result["auroc"] >= TISSUE_MIN_AUROC and result["tumor_called_tumor"] >= TISSUE_MIN_SENSITIVITY
                                        and result["normal_called_normal"] >= TISSUE_MIN_SPECIFICITY)
    return result


def _outcome_section(specialist: Dict, table: pd.DataFrame, X: np.ndarray, seed: int) -> Dict:
    section = specialist["outcome"]
    if section["status"] != "trained":
        return {"status": "no_model"}
    usable = ((table["tissue"] == "TUMOR") & table["os_time"].notna() & table["os_event"].notna() & (table["os_time"] > 0)).values
    # One tumor per patient, because repeat samples would count the same person twice.
    keep = np.zeros(len(table), dtype=bool)
    seen = set()
    for i, patient in enumerate(table["patient"].values):
        if usable[i] and patient not in seen:
            seen.add(patient)
            keep[i] = True
    n_events = int(table["os_event"].values[keep].sum()) if keep.any() else 0
    if n_events < OUTCOME_MIN_EVENTS:
        return {"status": "too_few_events", "n_patients": int(keep.sum()), "n_events": n_events}
    time, event = table["os_time"].values[keep], table["os_event"].values[keep].astype(int)
    rows = table[keep]
    deployed, clinical, genomic = section["model"], section["clinical_model"], section["genomic_model"]
    fold = np.zeros(len(time), dtype=int)
    risk_clinical = clinical_risk(clinical, rows)
    risk_genomic = linear_risk(genomic, rows, X[keep])
    paired = paired_concordance_bootstrap(time, event, risk_genomic, risk_clinical, fold, seed)
    return {
        "status": "tested", "endpoint_trained": section["endpoint"], "endpoint_tested": "OS",
        "n_patients": int(len(time)), "n_events": n_events,
        "clinical_variables_with_data": [c for c in clinical["clinical_columns"] if c in rows and rows[c].notna().any()],
        "genomic_feature_set": genomic["feature_set"], "deployed_feature_set": deployed["feature_set"],
        "adds_to_clinical_in_training": section["adds_to_clinical"],
        "concordance_clinical": concordance(time, event, risk_clinical),
        "concordance_genomic": concordance(time, event, risk_genomic),
        "clinical_ci95": paired["b_ci95"], "genomic_ci95": paired["a_ci95"],
        "gain_ci95": paired["delta_ci95"],
        "training_gain": section["metrics"]["gain_over_clinical"],
        "replicated": bool(paired["delta_ci95"][0] > 0),
    }


def validate_external(progress: Progress = None, seed: int = 42, directory: Path = SPECIALIST_DIR) -> Dict:
    from backend.python.compute.tumor_intelligence.cancer_router import GATE_MIN_PROBABILITY, router_path

    bridge: Bridge = joblib.load(bridge_path(directory))
    router = joblib.load(router_path(directory))
    probe = pd.read_csv(ensure_source("gdc_probemap"), sep="\t")
    mapping = gene_symbol_map(probe, bridge.genes, atlas_synonyms())
    wanted = {row for rows in mapping.values() for row in rows}

    cohorts: Dict[str, List[Tuple[pd.DataFrame, np.ndarray]]] = {}
    for project in EXTERNAL_RULES:
        if progress:
            progress(f"External validation: reading {project}")
        table = load_external_cohort(project)
        names, frame = read_tpm_matrix(ensure_source(f"ext_expr_{project}"), wanted,
                                       lambda header: [i for i, h in enumerate(header) if h in table.index])
        raw = to_gene_matrix(frame, bridge.genes, mapping)
        table = table.loc[names]
        for code in sorted(table["cancer"].unique()):
            mask = (table["cancer"] == code).values
            cohorts.setdefault(code, []).append((table[mask], raw[mask]))

    results: Dict[str, Dict] = {}
    classes = router["classes"]
    for code, parts in sorted(cohorts.items()):
        if progress:
            progress(f"External validation: scoring {code}")
        table = pd.concat([p[0] for p in parts])
        raw = np.vstack([p[1] for p in parts])
        specialist = joblib.load(specialist_path(code, directory))
        reference = specialist["reference"]["map"]
        X = aligned(bridge, raw, specialist["genes"], reference.mean)
        probabilities = type_probability_matrix(router, aligned(bridge, raw, router["genes"], router["genome"].mean))
        own = probabilities[:, classes.index(code)]
        top = np.array(classes)[probabilities.argmax(axis=1)]
        confused = pd.Series(top[top != code]).value_counts().head(3).to_dict()
        residual = reference.residual(X)
        results[code] = {
            "projects": sorted(table["project"].unique().tolist()),
            "n_samples": int(len(table)),
            "type_check": {
                "correct_top_choice": float(np.mean(top == code)),
                "own_samples_refused": float(np.mean(own < GATE_MIN_PROBABILITY)),
                "meets_criteria": bool(np.mean(own < GATE_MIN_PROBABILITY) <= TYPE_CHECK_MAX_FALSE_REFUSAL),
                "most_confused_with": {k: int(v) for k, v in confused.items()},
            },
            "familiarity_refused": float(np.mean(residual > specialist["reference"]["limit"])),
            "tumor_vs_normal": _tissue_section(specialist, table, X, seed),
            "outcome": _outcome_section(specialist, table, X, seed),
        }
    return {"seed": seed, "bridge_quality": bridge.quality, "criteria": {
        "tissue_min_auroc": TISSUE_MIN_AUROC, "tissue_min_sensitivity": TISSUE_MIN_SENSITIVITY,
        "tissue_min_specificity": TISSUE_MIN_SPECIFICITY, "type_check_max_false_refusal": TYPE_CHECK_MAX_FALSE_REFUSAL,
        "outcome_rule": "95% CI of genomic minus clinical concordance excludes zero", "outcome_min_events": OUTCOME_MIN_EVENTS,
    }, "cancers": results}
