"""
backend/python/compute/tumor_intelligence/star_input.py

Expression from the GDC STAR pipeline, as log2(TPM + 1). The newer cancer type model (cancer_typer.py) and the
newer tumor vs normal models were trained on this format, so for it they answer. Models trained on TCGA RSEM
values are not run on it, because their numbers would not mean what they meant in testing.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd

from backend.python.compute.tumor_intelligence.cancer_typer import TYPER_DIR
from backend.python.compute.tumor_intelligence.external_validation import atlas_synonyms, gene_symbol_map
from backend.python.compute.tumor_intelligence.genomic_data import ensure_source

RSEM = "rsem"
STAR_TPM = "star_tpm"
FORMATS = (RSEM, STAR_TPM)
STAR_INPUT_NOTICE = ("Expression must be log2(TPM + 1) from the GDC STAR pipeline, as in GDC's star_tpm files. "
                     "Genes may be Ensembl ids or gene symbols. Other pipelines need harmonizing first.")
TYPER_RESULTS_PATH = Path(__file__).resolve().parents[4] / "research" / "results" / "cancer_typing_v2_metrics.json"
GATE_METRICS_PATH = Path(__file__).resolve().parents[4] / "research" / "results" / "typer_gate_metrics.json"
COLORECTAL = ("COAD", "READ")
GATE_WARNING_RATE = 0.10
MAX_LOG_TPM = 25.0


@lru_cache(maxsize=1)
def load_typer() -> Optional[Dict]:
    path = TYPER_DIR / "typer.joblib"
    return joblib.load(path) if path.is_file() else None


@lru_cache(maxsize=2)
def _accepted_keys(genes: Tuple[str, ...]) -> Dict[str, List[str]]:
    """For each model gene, the input names that mean it: GDC Ensembl ids, with or without a version, and their symbols."""
    probe = pd.read_csv(ensure_source("gdc_probemap"), sep="\t")
    symbol_of = dict(zip(probe["id"].astype(str), probe["gene"].astype(str)))
    mapping = gene_symbol_map(probe, list(genes), atlas_synonyms())
    keys = {}
    for gene, rows in mapping.items():
        names = []
        for row in rows:
            names += [row, row.split(".")[0], symbol_of.get(row, "")]
        keys[gene] = list(dict.fromkeys(n for n in [gene, *names] if n))
    return keys


def to_model_genes(expression: Dict, genes: List[str]) -> Dict[str, float]:
    """
    {model gene: value}. Where several GDC ids stand for one gene, training kept the most expressed one across its
    cohort. A single sample has no cohort, so its highest value among those ids is used.
    """
    if not isinstance(expression, dict) or not expression:
        raise ValueError("expression must be an object of gene names and values.")
    for name, value in expression.items():
        value = float(value)
        if not np.isfinite(value) or value < 0 or value > MAX_LOG_TPM:
            raise ValueError(f"Expression for {name} must be log2(TPM + 1), between 0 and {MAX_LOG_TPM:g}.")
    keys = _accepted_keys(tuple(genes))
    found = {}
    for gene in genes:
        values = [float(expression[k]) for k in keys.get(gene, [gene]) if k in expression]
        if values:
            found[gene] = max(values)
    return found


def type_probabilities_star(artifact: Dict, values: Dict[str, float]) -> Tuple[Dict[str, float], float]:
    """The newer type model's probabilities, and the share of its genes supplied. A missing gene is NaN, as in its test."""
    from backend.python.compute.tumor_intelligence.cancer_typer import typer_probabilities

    genes = artifact["genes"]
    row = np.array([[values.get(g, np.nan) for g in genes]], dtype=np.float32)
    probabilities = typer_probabilities(artifact, row)[0]
    return {code: float(p) for code, p in zip(artifact["classes"], probabilities)}, float(np.isfinite(row).mean())


def declared_probability(probabilities: Dict[str, float], code: str) -> float:
    """COAD and READ are scored together: the model cannot tell them apart, and treatment rarely depends on it."""
    if code in COLORECTAL:
        return sum(probabilities.get(c, 0.0) for c in COLORECTAL)
    return probabilities[code]


@lru_cache(maxsize=1)
def gate_metrics() -> Optional[Dict]:
    return json.loads(GATE_METRICS_PATH.read_text(encoding="utf-8")) if GATE_METRICS_PATH.is_file() else None


def familiarity(artifact: Dict, values: Dict[str, float]) -> Dict:
    """How unlike the model's TCGA training tumors this sample is. Above the limit, the model's errors rose about fourfold."""
    metrics = gate_metrics()
    if not metrics:
        return {"status": "not_run", "reason": "No familiarity limit is on record. Run scripts/measure_typer_gate.py."}
    row = np.array([[values.get(g, 0.0) for g in artifact["genes"]]], dtype=np.float32)[:, artifact["columns"]]
    residual = float(artifact["genome"].residual(row)[0])
    return {"status": "unfamiliar" if residual > metrics["familiarity_limit"] else "familiar", "residual": residual,
            "limit": metrics["familiarity_limit"],
            "evidence": f"On outside GDC tumors, the model was wrong {metrics['error_when_unfamiliar'] * 100:.0f}% of the time above this limit "
                        f"and {metrics['error_when_familiar'] * 100:.0f}% below it."}


@lru_cache(maxsize=1)
def _typer_results() -> Optional[Dict]:
    return json.loads(TYPER_RESULTS_PATH.read_text(encoding="utf-8")) if TYPER_RESULTS_PATH.is_file() else None


def typer_validation(code: str) -> Dict:
    """What the one outside test of the type model showed for this cancer."""
    results = _typer_results()
    if not results:
        return {"status": "not_tested", "summary": "The type model has no outside test on record."}
    gdc = results["groups"].get("GDC STAR, primary", {})
    general = (f"Across cancers, its mean recall was {gdc.get('new_mean_cancer_recall', 0) * 100:.1f}% on GDC STAR data "
               f"and lower on other pipelines.")
    gate = (gate_metrics() or {}).get("per_cancer", {}).get(code)
    gate_note = {}
    if gate:
        gate_note["gateRefusedRate"] = gate["gate_refused"]
        if gate["gate_refused"] > GATE_WARNING_RATE:
            gate_note["gateWarning"] = (f"The type check refused {gate['gate_refused'] * 100:.0f}% of real {code} tumors from other GDC cohorts, "
                                        f"so a refusal here may be wrong.")
    entry = results["per_cancer"].get(code)
    if not entry:
        return {"status": "not_tested", "summary": f"{code} was not in the type model's outside test. {general}", **gate_note}
    summary = (f"In its one outside test, it named {code} correctly for {entry['new'] * 100:.1f}% of {entry['samples']} primary tumors "
               f"({', '.join(entry['cohorts'])}). {general}")
    weak = entry["new"] < 0.5
    return {"status": "weak" if weak else "tested", "summary": summary, "recall": entry["new"], "samples": entry["samples"], **gate_note,
            **({"warning": f"The type model often mistook {code} for another cancer in testing ({entry['confused']}), so a refusal here may be wrong."} if weak else {})}
