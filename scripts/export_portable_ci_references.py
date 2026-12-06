#!/usr/bin/env python3
"""
Exports lightweight, SHA-256-verified portable reference artifacts into `datasets/reference/`
so clean CI runners and Docker containers (where git-ignored `data/` is absent) reproduce exact
validated survival/ORR predictions and HPA v25 IHC lookups without synthetic fallbacks.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.python.compute.pathology.wsi_engine import HPA_IHC_ZIP, lookup_hpa_normal_ihc
from backend.python.compute.response_intelligence.outcome_models import (
    _load_or_fit_clinical_survival_models,
    _load_or_fit_laleh_early_response_model,
)

REF_DIR = ROOT / "datasets" / "reference"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    REF_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Export exact fitted PenalisedCoxPH + Laleh LogisticRegression coefficients
    surv = _load_or_fit_clinical_survival_models()
    orr = _load_or_fit_laleh_early_response_model()
    assert surv and orr is not None, "Local `data/` files required to export portable CI coefficients"

    surv_out = {}
    for code, b in surv.items():
        m = b["model"]
        entry = {k: v for k, v in b.items() if k != "model"}
        entry["fitted_cox_params"] = {
            "l2_penalty": m.l2_penalty,
            "beta": m.beta_.tolist(),
            "mean": m.mean_.tolist(),
            "std": m.std_.tolist(),
            "cov_beta": m.cov_beta_.tolist(),
            "unique_times": m.unique_times_.tolist(),
            "cum_base_hazard": m.cum_base_hazard_.tolist(),
        }
        surv_out[code] = entry

    orr_m = orr["model"]
    orr_out = {k: v for k, v in orr.items() if k != "model"}
    orr_out["fitted_logistic_params"] = {
        "coef": orr_m.coef_.tolist(),
        "intercept": orr_m.intercept_.tolist(),
        "classes": orr_m.classes_.tolist(),
    }

    coef_doc = {
        "schema_version": "1.0",
        "purpose": "Portable exact model parameters fitted on real TCGA CDR and Ghaffari Laleh et al. 2022 cohorts for clean CI/Docker execution",
        "survival_cohorts": surv_out,
        "early_recist_orr": orr_out,
    }
    coef_path = REF_DIR / "validated_outcome_coefficients.json"
    coef_path.write_text(json.dumps(coef_doc, indent=2) + "\n", encoding="utf-8")

    # 2. Export verified HPA v25 oncology target IHC rows
    genes = [
        "ERBB2", "EGFR", "MET", "ALK", "ROS1", "CD274", "BRCA1", "BRCA2",
        "KRAS", "BRAF", "PIK3CA", "ESR1", "PGR", "AR", "MLH1", "MSH2", "TP53", "PTEN",
    ]
    ihc_by_gene = {g: lookup_hpa_normal_ihc(g) for g in genes}
    assert len(ihc_by_gene["ERBB2"]) == 25, "Expected 25 ERBB2 rows from HPA v25"

    hpa_doc = {
        "schema_version": "1.0",
        "source": "Human Protein Atlas v25 normal_tissue.tsv.zip",
        "source_zip_sha256": sha256_file(HPA_IHC_ZIP),
        "genes": ihc_by_gene,
    }
    hpa_path = REF_DIR / "hpa_v25_oncology_ihc_extract.json"
    hpa_path.write_text(json.dumps(hpa_doc, indent=2) + "\n", encoding="utf-8")
    print(f"Exported {coef_path.relative_to(ROOT)} and {hpa_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
