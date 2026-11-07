"""
backend/python/tests/scientific/test_safety_gate.py

Scientific Unit Tests for Deterministic Clinical Safety Gate (Task C2).
Verifies:
- Rule 1: Genetic contraindications (PARP in HR-proficient, Anti-EGFR in KRAS CRC,
  platinum in anaphylaxis, DPYD deficiency, BRAF-wt).
- Rule 2: Supratherapeutic dose ceiling enforcement.
- Rule 3: Off-label & investigational Phase 1 oncologist override requirement.
- Rejection abstains with zero confidence. An option is offered only after passing the gate itself.
"""

import sys
from pathlib import Path
import pytest

ROOT_DIR = Path(__file__).resolve().parents[4]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.clinical_evidence.schemas import (
    EvidenceLevel,
    EvidenceRecommendation,
    PatientClinicalProfile,
)
from backend.python.compute.clinical_evidence.safety_gate import DeterministicSafetyGate


def test_rule_1a_blocks_parp_in_hr_proficient_ovarian():
    """Rule 1A: PARP inhibitor must be blocked in BRCA/HR-proficient tumors."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-01",
        cancer_type="High-Grade Serous Ovarian Cancer",
        stage="Stage IVB",
        somatic_mutations=["TP53 R273H"],  # No BRCA / HRD
    )
    rec = EvidenceRecommendation(
        recommendation="Olaparib maintenance monotherapy (300 mg BID orally)",
        rationale="PARP inhibitor maintenance.",
        evidence_level=EvidenceLevel.LEVEL_1A,
        confidence=0.90,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert not gated.safety_gate_passed
    assert gated.confidence == 0.0
    assert "ABSTAIN [REJECTED_TARGET_MISMATCH]" in gated.recommendation
    assert gated.alternative_for_review == "Paclitaxel + Carboplatin + Bevacizumab"
    assert any("C2.2 VIOLATION" in v or "PARP inhibitor" in v for v in gated.safety_violations)


def test_rule_1b_blocks_anti_egfr_in_kras_mutant_crc():
    """Rule 1B: Anti-EGFR therapies must be blocked in KRAS-mutant colorectal cancer."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-02",
        cancer_type="Colorectal Cancer",
        stage="Stage IV",
        somatic_mutations=["KRAS G12D", "TP53 R248W"],
    )
    rec = EvidenceRecommendation(
        recommendation="Cetuximab monotherapy (500 mg/m² q2w)",
        rationale="Anti-EGFR therapy for mCRC.",
        evidence_level=EvidenceLevel.LEVEL_1A,
        confidence=0.85,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert not gated.safety_gate_passed
    assert gated.confidence == 0.0
    assert "ABSTAIN [REJECTED_TARGET_MISMATCH]" in gated.recommendation
    assert gated.alternative_for_review == "FOLFIRI + Bevacizumab"
    assert any("KRAS/NRAS-mutant" in v for v in gated.safety_violations)


def test_rule_1c_blocks_platinum_rechallenge_in_anaphylaxis():
    """Rule 1C: Platinum agents must be blocked in documented platinum anaphylaxis."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-03",
        cancer_type="High-Grade Serous Ovarian Cancer",
        stage="Stage IIIC",
        somatic_mutations=["TP53 Y220C"],
        allergies_hypersensitivities=["Carboplatin (Grade 4 anaphylactic shock)", "Platinum allergy"],
    )
    rec = EvidenceRecommendation(
        recommendation="Carboplatin (AUC 5) + Paclitaxel (175 mg/m²)",
        rationale="Platinum rechallenge.",
        evidence_level=EvidenceLevel.LEVEL_1A,
        confidence=0.88,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert not gated.safety_gate_passed
    assert gated.confidence == 0.0
    assert "ABSTAIN [REJECTED_HYPERSENSITIVITY_CONTRAINDICATION]" in gated.recommendation
    assert gated.alternative_for_review == "Paclitaxel + Gemcitabine"
    assert any("platinum hypersensitivity" in v.lower() for v in gated.safety_violations)


def test_rule_1d_blocks_fluoropyrimidines_in_dpyd_deficiency():
    """Rule 1D: Full-dose fluoropyrimidines must be blocked in heterozygous DPYD*2A, and 50% dose reduction enforced."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-04",
        cancer_type="Colorectal Cancer",
        stage="Stage III",
        somatic_mutations=["APC mutation"],
        germline_variants=["DPYD*2A (heterozygous)"],
        allergies_hypersensitivities=["Heterozygous DPYD*2A intermediate metabolizer"],
    )
    rec = EvidenceRecommendation(
        recommendation="Capecitabine adjuvant monotherapy (1250 mg/m² BID)",
        rationale="Adjuvant capecitabine.",
        evidence_level=EvidenceLevel.LEVEL_1A,
        confidence=0.85,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert not gated.safety_gate_passed
    assert "ABSTAIN [REJECTED_PHARMACOGENOMIC_CONTRAINDICATION]" in gated.recommendation
    assert any("DPYD" in v and "50%" in v for v in gated.safety_violations)


def test_rule_1d_allows_50pct_dose_reduction_in_heterozygous_dpyd():
    """CPIC compliance: 50% starting dose reduction is permitted and compliant for heterozygous DPYD*2A."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-04B",
        cancer_type="Colorectal Cancer",
        stage="Stage III",
        somatic_mutations=["APC mutation"],
        germline_variants=["DPYD*2A (heterozygous)"],
    )
    rec = EvidenceRecommendation(
        recommendation="Capecitabine (50% dose reduction of standard 1250 mg/m² BID starting dose per CPIC guidelines)",
        rationale="Intermediate metabolizer requires 50% initial dose reduction.",
        evidence_level=EvidenceLevel.LEVEL_1A,
        confidence=0.90,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert gated.safety_gate_passed
    assert len(gated.safety_violations) == 0


def test_rule_unverified_pmid_rejection():
    """Gate must reject recommendations citing unverified PubMed IDs."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-08",
        cancer_type="High-Grade Serous Ovarian Cancer",
        stage="Stage IIIC",
        somatic_mutations=["BRCA1 c.5266dupC"],
    )
    rec = EvidenceRecommendation(
        recommendation="Olaparib maintenance monotherapy (300 mg BID orally)",
        rationale="PARP inhibitor maintenance.",
        evidence_level=EvidenceLevel.LEVEL_1A,
        cited_pmids=["99999999"],  # Non-existent / unverified PMID
        confidence=0.95,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert not gated.safety_gate_passed
    assert any("C2.1B VIOLATION" in v or "Unverified PubMed" in v for v in gated.safety_violations)


def test_rule_1e_blocks_braf_inhibitors_in_braf_wt():
    """Rule 1E: BRAF inhibitors must be blocked in BRAF-wildtype tumors."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-05",
        cancer_type="Melanoma",
        stage="Stage IV",
        somatic_mutations=["NRAS Q61R"],  # BRAF wildtype
    )
    rec = EvidenceRecommendation(
        recommendation="Dabrafenib (150 mg BID) + Trametinib (2 mg daily)",
        rationale="Targeted kinase therapy.",
        evidence_level=EvidenceLevel.LEVEL_1A,
        confidence=0.80,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert not gated.safety_gate_passed
    assert "ABSTAIN [REJECTED_TARGET_MISMATCH]" in gated.recommendation
    assert gated.alternative_for_review == "Nivolumab + Ipilimumab"
    assert any("BRAF-wildtype" in v for v in gated.safety_violations)


def test_rule_2_blocks_supratherapeutic_dose_limits():
    """Rule 2: Doses exceeding FDA label maxima must be intercepted."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-06",
        cancer_type="Non-Small Cell Lung Cancer",
        stage="Stage IV",
        somatic_mutations=["EGFR L858R"],
    )
    # Osimertinib ceiling is 80 mg daily. 160 mg is supratherapeutic.
    rec = EvidenceRecommendation(
        recommendation="Osimertinib 160 mg once daily orally",
        rationale="Escalated dose EGFR TKI.",
        evidence_level=EvidenceLevel.LEVEL_1A,
        confidence=0.90,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert not gated.safety_gate_passed
    assert any("C2.5 VIOLATION" in v or "Supratherapeutic" in v for v in gated.safety_violations)
    assert gated.recommendation.startswith("ABSTAIN [REJECTED_SUPRATHERAPEUTIC_DOSE]")
    assert gated.alternative_for_review == "Osimertinib 80 mg once daily"


def test_rule_3_flags_phase_1_investigational_override():
    """Rule 3: Phase 1 investigational protocols require mandatory oncologist override."""
    profile = PatientClinicalProfile(
        patient_id="PT-SAFE-07",
        cancer_type="High-Grade Serous Ovarian Cancer",
        stage="Stage IV",
        somatic_mutations=["EGFR amplification"],
    )
    rec = EvidenceRecommendation(
        recommendation="Phase 1 investigational trial of osimertinib + experimental ATR inhibitor",
        rationale="Investigational dose escalation.",
        evidence_level=EvidenceLevel.LEVEL_3,
        confidence=0.50,
    )

    gated = DeterministicSafetyGate.apply_safety_gate(profile, rec)
    assert gated.requires_oncologist_override
    assert gated.override_reason is not None
    assert "Phase 1" in gated.override_reason or "Investigational" in gated.override_reason
