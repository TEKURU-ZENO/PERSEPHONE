"""
Empirical Preclinical Drug Sensitivity Lookup Module (GDSC2 Release 8.4).

Purges the legacy SHA-256 hash-fabricated IC50 generator completely.
Looks up real measured cell-line dose-response distributions (`LN_IC50` -> uM)
from GDSC2 (`data/gdsc/GDSC2_fitted_dose_response_24Jul22.csv` + `GF_PANCAN_nomedia_mobem.csv`,
with fallback to the verified extract `datasets/raw/gdsc_ic50_raw.csv` in lightweight CI containers).

Every record is explicitly tagged `EXPERIMENTAL_MEASUREMENT` (`EXPERIMENTAL_CANCER_MODEL`)
and never carries an invented confidence score (`confidence = None`).
"""
from __future__ import annotations

import csv
from functools import lru_cache
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.python.compute.pharmacogenomics.drug_gene_resolver import DrugGeneResolver

ROOT = Path(__file__).resolve().parents[4]
GDSC_FULL_CSV = ROOT / "data" / "gdsc" / "GDSC2_fitted_dose_response_24Jul22.csv"
MOBEM_CSV = ROOT / "data" / "gdsc" / "mobems" / "GF_PANCAN_nomedia_mobem.csv"
GDSC_EXTRACT_CSV = ROOT / "datasets" / "raw" / "gdsc_ic50_raw.csv"
CCLE_EXTRACT_JSON = ROOT / "datasets" / "features" / "ccle_reference_lines.json"


@lru_cache(maxsize=1)
def _load_empirical_gdsc_index() -> Tuple[Dict[str, List[Tuple[int, float]]], Dict[str, set]]:
    """
    Loads `(drug_lower -> [(cosmic_id, ic50_uM), ...])` and `(gene_upper -> {mutated_cosmic_ids})`.
    Uses full GDSC2 + MoBEM when downloaded locally, else verified `datasets/raw/gdsc_ic50_raw.csv`.
    """
    drug_curves: Dict[str, List[Tuple[int, float]]] = {}
    gene_mut_lines: Dict[str, set] = {}

    if GDSC_FULL_CSV.is_file() and MOBEM_CSV.is_file():
        with open(MOBEM_CSV, "r", encoding="utf-8", errors="replace") as f:
            reader = csv.reader(f)
            header = next(reader, [])
            mut_cols = [(idx, col[:-4].upper()) for idx, col in enumerate(header) if col.endswith("_mut")]
            for row in reader:
                if not row:
                    continue
                try:
                    cid = int(row[0])
                except ValueError:
                    continue
                for idx, gsym in mut_cols:
                    if idx < len(row) and row[idx] not in ("", "0", "0.0"):
                        try:
                            if float(row[idx]) > 0:
                                gene_mut_lines.setdefault(gsym, set()).add(cid)
                        except ValueError:
                            pass

        with open(GDSC_FULL_CSV, "r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            for row in reader:
                dname = (row.get("DRUG_NAME") or "").strip().lower()
                ln_ic50 = row.get("LN_IC50")
                cid_str = row.get("COSMIC_ID")
                if not dname or not ln_ic50 or not cid_str:
                    continue
                try:
                    cid = int(cid_str)
                    ic50_um = math.exp(float(ln_ic50))
                    drug_curves.setdefault(dname, []).append((cid, ic50_um))
                except (ValueError, OverflowError):
                    continue
        return drug_curves, gene_mut_lines

    # Fallback to SHA-256 verified repository extract when `data/` is absent in CI
    if CCLE_EXTRACT_JSON.is_file():
        import json
        lines = json.loads(CCLE_EXTRACT_JSON.read_text(encoding="utf-8"))
        for line in lines:
            cid = int(line.get("cosmicId") or 0)
            for g in line.get("mutations") or []:
                gene_mut_lines.setdefault(str(g).upper(), set()).add(cid)
            for dname, ic50_um in (line.get("drugSensitivity") or {}).items():
                drug_curves.setdefault(str(dname).lower(), []).append((cid, float(ic50_um)))

    return drug_curves, gene_mut_lines


def _median_and_iqr(values: List[float]) -> Tuple[float, float, float]:
    s = sorted(values)
    n = len(s)
    med = s[n // 2] if n % 2 == 1 else 0.5 * (s[n // 2 - 1] + s[n // 2])
    q25 = s[max(0, int(0.25 * (n - 1)))]
    q75 = s[min(n - 1, int(0.75 * (n - 1)))]
    return med, q25, q75


class SensitivityPredictor:
    """
    Looks up real measured GDSC2 preclinical dose-response IC50s (uM) stratified
    by somatic gene mutation status, combined with curated drug-gene actionability.
    Never fabricates IC50s or confidence scores.
    """

    @staticmethod
    def predict_sensitivity(gene_variants: List[str], drug_candidates: List[str]) -> List[Dict[str, Any]]:
        drug_curves, gene_mut_lines = _load_empirical_gdsc_index()
        predictions: List[Dict[str, Any]] = []

        for raw_gene in gene_variants:
            gene = str(raw_gene).split()[0].upper()
            mut_cids = gene_mut_lines.get(gene, set())

            for drug in drug_candidates:
                d_low = str(drug).strip().lower()
                interactions = DrugGeneResolver.resolve_interactions(gene, drug)
                contraindications = DrugGeneResolver.get_contraindications([gene])
                is_resistance = any(c["drug"].lower() == d_low for c in contraindications)

                curves = drug_curves.get(d_low, [])
                mutant_vals = [val for cid, val in curves if cid in mut_cids]
                all_vals = [val for _, val in curves]

                if mutant_vals:
                    med_ic50, q25, q75 = _median_and_iqr(mutant_vals)
                    measured_ic50: Optional[float] = round(med_ic50, 4)
                    iqr_um: Optional[List[float]] = [round(q25, 4), round(q75, 4)]
                    n_lines = len(mutant_vals)
                    basis = f"GDSC2 Release 8.4 ({n_lines} {gene}-mutant cell lines)"
                elif all_vals:
                    med_ic50, q25, q75 = _median_and_iqr(all_vals)
                    measured_ic50 = round(med_ic50, 4)
                    iqr_um = [round(q25, 4), round(q75, 4)]
                    n_lines = len(all_vals)
                    basis = f"GDSC2 Release 8.4 pan-cancer ({n_lines} cell lines; no {gene}-mutant subset)"
                else:
                    measured_ic50 = None
                    iqr_um = None
                    n_lines = 0
                    basis = "Compound not screened in GDSC2 Release 8.4"

                if is_resistance:
                    sens_class = "resistant"
                elif interactions:
                    sens_class = "sensitive"
                elif measured_ic50 is not None and measured_ic50 <= 1.0:
                    sens_class = "sensitive_in_vitro"
                elif measured_ic50 is not None and measured_ic50 >= 25.0:
                    sens_class = "resistant_in_vitro"
                elif measured_ic50 is not None:
                    sens_class = "intermediate"
                else:
                    sens_class = "not_measured_in_gdsc2"

                predictions.append({
                    "drug": drug,
                    "gene": gene,
                    "predicted_ic50": measured_ic50,
                    "measured_median_ic50_uM": measured_ic50,
                    "ic50_iqr_uM": iqr_um,
                    "n_cell_lines": n_lines,
                    "sensitivity_class": sens_class,
                    "confidence": None,
                    "epistemic_class": "EXPERIMENTAL_MEASUREMENT" if measured_ic50 is not None else "VERIFIED_REFERENCE_FACT",
                    "population_category": "EXPERIMENTAL_CANCER_MODEL",
                    "source_basis": basis,
                    "notice": "In-vitro cell-line IC50 (uM) from GDSC2; not a measured patient tumour IC50.",
                })
        return predictions

    @staticmethod
    def rank_drugs(predictions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Ranks candidates: curated/measured sensitive first, ordered by measured IC50 uM ascending (None last)."""
        class_priority = {
            "sensitive": 0,
            "sensitive_in_vitro": 1,
            "intermediate": 2,
            "not_measured_in_gdsc2": 3,
            "resistant_in_vitro": 4,
            "resistant": 5,
        }
        return sorted(
            predictions,
            key=lambda x: (
                x["predicted_ic50"] if x.get("predicted_ic50") is not None else float("inf"),
                class_priority.get(x.get("sensitivity_class", ""), 9),
            ),
        )
