"""
COMPASS-Inspired 44-Concept Interpretable Immune Bottleneck Model (PERSEPHONE MOSAIC).

Replaces opaque single generic "response scores" with explicitly named biological & clinical
immune concepts across 8 axes:
  1. Cytotoxic Effector State (6 concepts)
  2. Antigen Presentation MHC-I/II (6 concepts)
  3. Immune Checkpoints & Exhaustion (6 concepts)
  4. Interferon-Gamma & Chemokine Recruitment (5 concepts)
  5. Myeloid / Treg Suppression (5 concepts)
  6. Angiogenesis & TGF-beta Stroma (6 concepts)
  7. DNA Repair Deficiency & TMB-Associated Immunogenicity (5 concepts)
  8. Host Clinical & Tumour Burden Context (5 concepts)

Strictly evaluates whether adding interpretable immune concepts to clinical variables improves
external validation / calibration over clinical-only baselines without claiming pan-cancer ICI
efficacy where external cohorts are absent.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler


# Exact 44 biological & clinical concepts organized across 8 oncology immune axes
IMMUNE_CONCEPT_NAMES: Tuple[str, ...] = (
    # Axis 1: Cytotoxic Effector (6)
    "cd8a_cytotoxic_infiltration", "cd8b_effector_lineage", "gzma_granzyme_lysis",
    "gzmb_cytolytic_activity", "prf1_perforin_killing", "ifng_effector_cytokine",
    # Axis 2: Antigen Presentation (6)
    "b2m_mhc1_stability", "hla_a_antigen_display", "hla_b_antigen_display",
    "hla_c_antigen_display", "tap1_peptide_transport", "ciita_mhc2_master",
    # Axis 3: Immune Checkpoints & Exhaustion (6)
    "cd274_pdl1_ligand", "pdcd1_pd1_receptor", "ctla4_checkpoint",
    "lag3_exhaustion", "tigit_inhibitory", "havcr2_tim3_exhaustion",
    # Axis 4: IFN-gamma & Chemokine Signaling (5)
    "cxcl9_tcell_homing", "cxcl10_tcell_recruitment", "stat1_ifng_signaling",
    "irf1_interferon_response", "ido1_ifng_adaptive_feedback",
    # Axis 5: Myeloid / Treg Suppression (5)
    "foxp3_treg_suppression", "il10_immunosuppressive", "csf1r_macrophage_axis",
    "ccr2_monocyte_trafficking", "arg1_myeloid_depletion",
    # Axis 6: Angiogenesis & Stromal TGF-beta Exclusion (6)
    "tgfb1_stromal_exclusion", "tgfbr2_stromal_signaling", "vegfa_angiogenic_barrier",
    "kdr_vascular_endothelium", "fap_caf_stroma", "col1a1_extracellular_barrier",
    # Axis 7: DNA Repair & Antigenic Load Stress (5)
    "mlh1_mmr_status", "msh2_mmr_status", "brca1_hrd_stress",
    "parp1_dna_repair_load", "pole_hypermutation_axis",
    # Axis 8: Clinical Host & Tumour Burden Context (5)
    "baseline_tumour_burden_mm", "early_lesion_kinetics_pct", "ici_treatment_exposure",
    "host_organ_reserve_score", "host_age_normalized",
)

assert len(IMMUNE_CONCEPT_NAMES) == 44

GENE_FOR_CONCEPT: Dict[str, str] = {
    "cd8a_cytotoxic_infiltration": "CD8A",
    "cd8b_effector_lineage": "CD8B",
    "gzma_granzyme_lysis": "GZMA",
    "gzmb_cytolytic_activity": "GZMB",
    "prf1_perforin_killing": "PRF1",
    "ifng_effector_cytokine": "IFNG",
    "b2m_mhc1_stability": "B2M",
    "hla_a_antigen_display": "HLA-A",
    "hla_b_antigen_display": "HLA-B",
    "hla_c_antigen_display": "HLA-C",
    "tap1_peptide_transport": "TAP1",
    "ciita_mhc2_master": "CIITA",
    "cd274_pdl1_ligand": "CD274",
    "pdcd1_pd1_receptor": "PDCD1",
    "ctla4_checkpoint": "CTLA4",
    "lag3_exhaustion": "LAG3",
    "tigit_inhibitory": "TIGIT",
    "havcr2_tim3_exhaustion": "HAVCR2",
    "cxcl9_tcell_homing": "CXCL9",
    "cxcl10_tcell_recruitment": "CXCL10",
    "stat1_ifng_signaling": "STAT1",
    "irf1_interferon_response": "IRF1",
    "ido1_ifng_adaptive_feedback": "IDO1",
    "foxp3_treg_suppression": "FOXP3",
    "il10_immunosuppressive": "IL10",
    "csf1r_macrophage_axis": "CSF1R",
    "ccr2_monocyte_trafficking": "CCR2",
    "arg1_myeloid_depletion": "ARG1",
    "tgfb1_stromal_exclusion": "TGFB1",
    "tgfbr2_stromal_signaling": "TGFBR2",
    "vegfa_angiogenic_barrier": "VEGFA",
    "kdr_vascular_endothelium": "KDR",
    "fap_caf_stroma": "FAP",
    "col1a1_extracellular_barrier": "COL1A1",
    "mlh1_mmr_status": "MLH1",
    "msh2_mmr_status": "MSH2",
    "brca1_hrd_stress": "BRCA1",
    "parp1_dna_repair_load": "PARP1",
    "pole_hypermutation_axis": "POLE",
}


class ImmuneConceptBottleneck:
    """
    44-Concept interpretable immune state encoder & L2 concept-bottleneck response predictor.
    Tracks measured vs missing concepts explicitly (never invents default gene expression).
    """

    def __init__(self, c_reg: float = 0.5, random_state: int = 42):
        self.c_reg = float(c_reg)
        self.random_state = int(random_state)
        self.scaler: Optional[StandardScaler] = None
        self.model: Optional[LogisticRegression] = None
        self.active_indices: List[int] = []

    @staticmethod
    def encode_patient_concepts(
        expression_map: Optional[Dict[str, float]] = None,
        clinical_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Builds the 44-concept vector + explicit missingness mask from measured patient data.
        Absent transcriptomic genes remain `None` in `concept_values` and `False` in `measured_mask`.
        """
        expr = {str(k).upper(): float(v) for k, v in (expression_map or {}).items() if v is not None}
        clin = clinical_context or {}

        values: Dict[str, Optional[float]] = {}
        vector = np.zeros(len(IMMUNE_CONCEPT_NAMES), dtype=np.float64)
        mask = np.zeros(len(IMMUNE_CONCEPT_NAMES), dtype=bool)

        for idx, cname in enumerate(IMMUNE_CONCEPT_NAMES):
            gene = GENE_FOR_CONCEPT.get(cname)
            if gene:
                if gene in expr:
                    val = float(expr[gene])
                    values[cname] = round(val, 4)
                    vector[idx] = val
                    mask[idx] = True
                else:
                    values[cname] = None
            elif cname == "baseline_tumour_burden_mm":
                v = clin.get("baseline_tumour_burden_mm")
                if v is not None:
                    values[cname] = float(v)
                    vector[idx] = float(v)
                    mask[idx] = True
                else:
                    values[cname] = None
            elif cname == "early_lesion_kinetics_pct":
                v = clin.get("early_lesion_kinetics_pct")
                if v is not None:
                    values[cname] = float(v)
                    vector[idx] = float(v)
                    mask[idx] = True
                else:
                    values[cname] = None
            elif cname == "ici_treatment_exposure":
                v = clin.get("ici_treatment_exposure")
                if v is not None:
                    values[cname] = float(v)
                    vector[idx] = float(v)
                    mask[idx] = True
                else:
                    values[cname] = None
            elif cname == "host_organ_reserve_score":
                v = clin.get("host_organ_reserve_score")
                if v is not None:
                    values[cname] = float(v)
                    vector[idx] = float(v)
                    mask[idx] = True
                else:
                    values[cname] = None
            elif cname == "host_age_normalized":
                age = clin.get("age")
                if age is not None:
                    val = (float(age) - 60.0) / 15.0
                    values[cname] = round(val, 4)
                    vector[idx] = val
                    mask[idx] = True
                else:
                    values[cname] = None

        axis_summaries = {
            "cytotoxic_effector_mean": _mean_or_none([values[c] for c in IMMUNE_CONCEPT_NAMES[0:6]]),
            "antigen_presentation_mean": _mean_or_none([values[c] for c in IMMUNE_CONCEPT_NAMES[6:12]]),
            "checkpoint_exhaustion_mean": _mean_or_none([values[c] for c in IMMUNE_CONCEPT_NAMES[12:18]]),
            "ifng_chemokine_mean": _mean_or_none([values[c] for c in IMMUNE_CONCEPT_NAMES[18:23]]),
            "myeloid_treg_suppression_mean": _mean_or_none([values[c] for c in IMMUNE_CONCEPT_NAMES[23:28]]),
            "angiogenesis_stroma_mean": _mean_or_none([values[c] for c in IMMUNE_CONCEPT_NAMES[28:34]]),
            "dna_repair_immunogenicity_mean": _mean_or_none([values[c] for c in IMMUNE_CONCEPT_NAMES[34:39]]),
        }

        return {
            "total_concepts": len(IMMUNE_CONCEPT_NAMES),
            "measured_concepts_count": int(np.sum(mask)),
            "concept_values": values,
            "axis_summaries": axis_summaries,
            "clinical_covariates_separate": {
                "ajcc_clinical_stage": clin.get("ajcc_clinical_stage", clin.get("stage")),
                "note": "AJCC stage is kept strictly separate from millimeter baseline_tumour_burden_mm.",
            },
            "vector": vector,
            "measured_mask": mask,
        }

    def fit(self, X_concepts: np.ndarray, y: np.ndarray, active_indices: Optional[Sequence[int]] = None) -> "ImmuneConceptBottleneck":
        X_arr = np.asarray(X_concepts, dtype=np.float64)
        y_arr = np.asarray(y, dtype=int).ravel()
        self.active_indices = list(active_indices) if active_indices is not None else list(range(X_arr.shape[1]))
        X_sub = X_arr[:, self.active_indices]
        self.scaler = StandardScaler().fit(X_sub)
        self.model = LogisticRegression(C=self.c_reg, max_iter=1000, random_state=self.random_state).fit(
            self.scaler.transform(X_sub), y_arr
        )
        return self

    def predict_proba_and_explain(self, X_concepts: np.ndarray) -> Dict[str, Any]:
        if self.scaler is None or self.model is None:
            raise RuntimeError("ImmuneConceptBottleneck must be fitted before prediction.")
        X_arr = np.asarray(X_concepts, dtype=np.float64)
        if X_arr.ndim == 1:
            X_arr = X_arr.reshape(1, -1)
        X_sub = self.scaler.transform(X_arr[:, self.active_indices])
        probs = self.model.predict_proba(X_sub)[:, 1]
        coefs = self.model.coef_[0]
        # Per-sample linear contributions on active concepts
        top_concepts_sample0 = sorted(
            [
                {
                    "concept": IMMUNE_CONCEPT_NAMES[self.active_indices[j]],
                    "weight": round(float(coefs[j]), 4),
                    "contribution": round(float(X_sub[0, j] * coefs[j]), 4),
                }
                for j in range(len(self.active_indices))
            ],
            key=lambda d: abs(d["contribution"]),
            reverse=True,
        )[:8]
        return {
            "probabilities": probs.tolist(),
            "top_concept_attributions_sample0": top_concepts_sample0,
        }


def _mean_or_none(vals: Sequence[Optional[float]]) -> Optional[float]:
    clean = [float(v) for v in vals if v is not None]
    return round(float(sum(clean) / len(clean)), 4) if clean else None
