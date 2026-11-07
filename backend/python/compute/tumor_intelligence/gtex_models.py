"""
backend/python/compute/tumor_intelligence/gtex_models.py

Normal tissue from GTEx healthy donors, for cancers where TCGA has too few normal samples.

GTEx tissue was collected and processed differently from tumors, which can make a model look better
than it is. So the same approach is first trained on cancers that do have TCGA normals, then tested on
those real normals, which it never saw. GTEx models are used only if that benchmark passes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Dict, List, Optional

import joblib
import numpy as np
import pandas as pd

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS, CancerType
from backend.python.compute.tumor_intelligence.cancer_trainer import (
    NORMAL_TISSUE_CODE,
    SPECIALIST_DIR,
    _select_primary_tumors,
    restrict_to_genes,
    train_tumor_vs_normal,
)
from backend.python.compute.tumor_intelligence.datasets import DATA_DIR
from backend.python.compute.tumor_intelligence.external_validation import (
    BRIDGE_HOLDOUT,
    Bridge,
    _BridgeStats,
    atlas_synonyms,
    bridge_path,
    gene_symbol_map,
    read_tpm_matrix,
    to_gene_matrix,
)
from backend.python.compute.tumor_intelligence.genomic_data import (
    GENOMICS_FOLDER,
    ExpressionMatrix,
    ensure_source,
    load_expression,
    load_robust_genes,
    patient_of,
    robust_genes_path,
    sample_type,
)
from backend.python.compute.tumor_intelligence.malignancy_model import _call

# Only tissues that match where the cancer arises. CHOL, DLBC, LAML, MESO, SARC, THYM and UVM have no
# such tissue in GTEx, so they stay without a tumor vs normal model.
GTEX_TISSUES: Dict[str, List[str]] = {
    "ACC": ["Adrenal Gland"], "PCPG": ["Adrenal Gland"],
    "CESC": ["Cervix - Ectocervix", "Cervix - Endocervix"],
    "GBM": ["Brain - Cortex", "Brain - Frontal Cortex (Ba9)", "Brain - Anterior Cingulate Cortex (Ba24)"],
    "LGG": ["Brain - Cortex", "Brain - Frontal Cortex (Ba9)", "Brain - Anterior Cingulate Cortex (Ba24)"],
    "OV": ["Ovary"], "PAAD": ["Pancreas"],
    "SKCM": ["Skin - Sun Exposed (Lower Leg)", "Skin - Not Sun Exposed (Suprapubic)"],
    "TGCT": ["Testis"], "UCS": ["Uterus"],
}
# Cancers with real TCGA normals, used to test the approach on normals the model never saw.
BENCHMARK_TISSUES: Dict[str, List[str]] = {
    "BRCA": ["Breast - Mammary Tissue"], "LUAD": ["Lung"], "LUSC": ["Lung"], "KIRC": ["Kidney - Cortex"], "KIRP": ["Kidney - Cortex"],
    "LIHC": ["Liver"], "PRAD": ["Prostate"], "THCA": ["Thyroid"], "COAD": ["Colon - Transverse", "Colon - Sigmoid"],
    "READ": ["Colon - Sigmoid"], "STAD": ["Stomach"], "UCEC": ["Uterus"], "ESCA": ["Esophagus - Mucosa"],
}
# Fixed before the benchmark was run.
BENCHMARK_MIN_MEDIAN_NORMALS_CALLED_NORMAL = 0.90
BENCHMARK_MIN_MEDIAN_TUMORS_CALLED_TUMOR = 0.90
TOIL_OFFSET = 0.001
ROBUST_MIN_CORRELATION = 0.8
Progress = Optional[Callable[[str], None]]


def toil_bridge_path(directory: Path = SPECIALIST_DIR) -> Path:
    return directory / "toil_bridge.joblib"


def gtex_cache_path(data_dir: Path = DATA_DIR) -> Path:
    return data_dir / GENOMICS_FOLDER / "toil" / "gtex_normals.npz"


def benchmark_path(directory: Path = SPECIALIST_DIR) -> Path:
    return directory / "gtex_benchmark.json"


def _to_log2_tpm_plus_one(values: np.ndarray) -> np.ndarray:
    """Toil stores log2(TPM + 0.001). The bridge works on log2(TPM + 1), like the GDC files."""
    return np.log2(np.maximum(np.power(2.0, values) - TOIL_OFFSET, 0.0) + 1.0).astype(np.float32)


def fit_toil_bridge(progress: Progress = None, seed: int = 42, directory: Path = SPECIALIST_DIR) -> Bridge:
    """Fits the conversion on TCGA samples in both pipelines and caches the GTEx tissues the models use."""
    if progress:
        progress("Reading the GTEx and TCGA recompute. This is a large file and takes several minutes.")
    phenotype = pd.read_csv(ensure_source("toil_phenotype"), sep="\t", encoding="latin1", compression="gzip")
    categories = {c for table in (GTEX_TISSUES, BENCHMARK_TISSUES) for names in table.values() for c in names}
    gtex = phenotype[(phenotype["_study"] == "GTEX") & phenotype["detailed_category"].isin(categories)]
    gtex_category = dict(zip(gtex["sample"], gtex["detailed_category"]))
    tcga = set(phenotype.loc[phenotype["_study"] == "TCGA", "sample"])

    probe = pd.read_csv(ensure_source("toil_probemap"), sep="\t")
    genes = load_expression(sorted(CANCERS)[0]).genes
    mapping = gene_symbol_map(probe, genes, atlas_synonyms())
    wanted = {row for rows in mapping.values() for row in rows}
    names, frame = read_tpm_matrix(ensure_source("toil_expression"), wanted,
                                   lambda header: [i for i, h in enumerate(header) if h in tcga or h in gtex_category])
    values = _to_log2_tpm_plus_one(to_gene_matrix(frame, genes, mapping))
    del frame
    position = {name: i for i, name in enumerate(names)}

    stats = _BridgeStats(len(genes))
    holdout = _BridgeStats(len(genes))
    rng = np.random.default_rng(seed)
    for code in sorted(CANCERS):
        if progress:
            progress(f"Toil bridge: {code}")
        expression = load_expression(code)
        shared = [i for i, sample in enumerate(expression.samples) if sample in position]
        x = values[[position[expression.samples[i]] for i in shared]]
        y = expression.values[shared]
        hold = rng.random(len(shared)) < BRIDGE_HOLDOUT
        stats.update(x[~hold], y[~hold])
        holdout.update(x[hold], y[hold])
    intercept, slope, available = stats.line()
    gene_r = holdout.correlation()
    bridge = Bridge(genes, intercept.astype(np.float32), slope.astype(np.float32), available, {
        "genes_total": int(len(genes)), "genes_converted": int(available.sum()),
        "held_out_median_gene_correlation": float(np.nanmedian(gene_r)),
    }, gene_r.astype(np.float32))
    directory.mkdir(parents=True, exist_ok=True)
    joblib.dump(bridge, toil_bridge_path(directory), compress=3)

    gtex_names = [n for n in names if n in gtex_category]
    cache = gtex_cache_path()
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, values=values[[position[n] for n in gtex_names]], samples=np.array(gtex_names),
                        categories=np.array([gtex_category[n] for n in gtex_names]))
    return bridge


def write_robust_genes(directory: Path = SPECIALIST_DIR) -> List[str]:
    """
    Keeps genes whose values agree across pipelines on TCGA samples held out from the bridges. Only TCGA
    decides this. Near-silent genes in the older data, such as small RNAs, fail and stop dominating models.
    """
    star: Bridge = joblib.load(bridge_path(directory))
    toil: Bridge = joblib.load(toil_bridge_path(directory))
    keep = star.available & toil.available & (star.gene_r >= ROBUST_MIN_CORRELATION) & (toil.gene_r >= ROBUST_MIN_CORRELATION)
    genes = [gene for gene, kept in zip(star.genes, keep) if kept]
    robust_genes_path(directory).write_text(json.dumps(genes), encoding="utf-8")
    return genes


def load_gtex_normals(categories: List[str], genes: List[str], directory: Path = SPECIALIST_DIR) -> ExpressionMatrix:
    """GTEx samples on the TCGA scale, for the chosen tissues and genes."""
    cache = np.load(gtex_cache_path())
    bridge: Bridge = joblib.load(toil_bridge_path(directory))
    chosen = np.isin(cache["categories"], categories)
    converted = bridge.apply(cache["values"][chosen], np.zeros(len(bridge.genes), dtype=np.float32))
    position = {gene: i for i, gene in enumerate(bridge.genes)}
    return ExpressionMatrix(genes, cache["samples"][chosen].tolist(), converted[:, [position[g] for g in genes]])


def gtex_approved(directory: Path = SPECIALIST_DIR) -> bool:
    """GTEx models are trained only after the benchmark on real normals has passed."""
    path = benchmark_path(directory)
    return (gtex_cache_path().is_file() and toil_bridge_path(directory).is_file() and path.is_file()
            and bool(json.loads(path.read_text(encoding="utf-8"))["passes"]))


def train_with_gtex(cancer: CancerType, expression: ExpressionMatrix, tumors: List[int], clinical: pd.DataFrame,
                    panel_index: np.ndarray, seed: int, categories: List[str]) -> Dict:
    normals = load_gtex_normals(categories, expression.genes)
    tumor_values = expression.values[tumors]
    combined = ExpressionMatrix(expression.genes, [expression.samples[i] for i in tumors] + normals.samples,
                                np.vstack([tumor_values, normals.values]))
    result = train_tumor_vs_normal(cancer, combined, list(range(len(tumors))), list(range(len(tumors), len(combined.samples))),
                                   clinical, panel_index, seed)
    if result["status"] == "trained":
        result["normal_source"] = "GTEx"
        result["gtex_tissues"] = categories
    return result


def benchmark_one(code: str, seed: int = 42) -> Dict:
    """Trains tumors against GTEx normals, then tests on real TCGA normals that took no part in training."""
    from backend.python.compute.tumor_intelligence.cancer_trainer import _shared_sources, panel_positions
    from backend.python.compute.tumor_intelligence.genomic_data import clinical_table

    cancer = CANCERS[code]
    outcomes, _, atlas, _ = _shared_sources()
    full = load_expression(code)
    robust = load_robust_genes()
    expression = restrict_to_genes(full, robust) if robust else full
    clinical = clinical_table(cancer, outcomes)
    tumors = _select_primary_tumors(cancer, expression.samples)
    real_normals = [i for i, b in enumerate(expression.samples) if sample_type(b) == NORMAL_TISSUE_CODE]
    section = train_with_gtex(cancer, expression, tumors, clinical, panel_positions(cancer, expression, atlas), seed, BENCHMARK_TISSUES[code])
    if section["status"] != "trained":
        return {"cancer": code, "status": "refused", "reason": section.get("reason")}
    model = section["model"]
    X = expression.values[real_normals]
    logit = model["intercept"] + ((X - model["mean"]) / model["std"]) @ model["weights"]
    calls = _call(1.0 / (1.0 + np.exp(-logit)), model["thresholds"])
    return {
        "cancer": code, "status": "tested", "n_gtex_normals": section["metrics"]["n_normal"], "n_real_normals": len(real_normals),
        "n_tumors": section["metrics"]["n_tumor"], "auroc_against_gtex": section["metrics"]["auroc"],
        "tumors_called_tumor": section["metrics"]["tumors_called_tumor"],
        "real_normals_called_normal": float(np.mean(calls == "BENIGN")),
        "real_normals_called_tumor": float(np.mean(calls == "MALIGNANT")),
        "real_normals_indeterminate": float(np.mean(calls == "INDETERMINATE")),
    }


def summarize_benchmark(rows: List[Dict]) -> Dict:
    tested = [r for r in rows if r["status"] == "tested"]
    called_normal = float(np.median([r["real_normals_called_normal"] for r in tested])) if tested else 0.0
    called_tumor = float(np.median([r["tumors_called_tumor"] for r in tested])) if tested else 0.0
    return {
        "rows": rows, "median_real_normals_called_normal": called_normal, "median_tumors_called_tumor": called_tumor,
        "min_median_normals_called_normal": BENCHMARK_MIN_MEDIAN_NORMALS_CALLED_NORMAL,
        "min_median_tumors_called_tumor": BENCHMARK_MIN_MEDIAN_TUMORS_CALLED_TUMOR,
        "passes": bool(tested and called_normal >= BENCHMARK_MIN_MEDIAN_NORMALS_CALLED_NORMAL
                       and called_tumor >= BENCHMARK_MIN_MEDIAN_TUMORS_CALLED_TUMOR),
    }
