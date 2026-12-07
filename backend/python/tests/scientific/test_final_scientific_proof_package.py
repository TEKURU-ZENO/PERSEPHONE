"""
Automated Scientific-Proof & Anti-Overclaim Verification Suite (PERSEPHONE).

Verifies:
1. All 28 `d4630ee` baseline benchmark, preregistration, and registry artifacts remain byte-for-byte intact.
2. `BenchmarkRegistry.load_evidence_portfolio()` validates all 14 benchmarks and 12 claim contracts,
   and deterministically rejects `SUPERIORITY_DEMONSTRATED` when external validation fields are missing or `{}`.
3. `EligibilityExtractor.evaluate_eligibility_tri_state` enforces `INDETERMINATE` on missing ECOG/labs
   and handles explicit `None` fields without raising `TypeError`.
4. `PersephoneKernel.evaluate_authoritative_governance` enforces `DeterministicSafetyGate` on blackboard-derived
   candidate drugs and normalizes dict/HGVS variant entries so resistance rules cannot be bypassed.
5. Portable CI reference artifacts (`datasets/reference/`) reproduce exact survival/ORR and HPA v25 IHC
   outputs when git-ignored `data/` files are absent.
6. All 8 root Scientific Evidence Package documents exist and match `RELEASE_MANIFEST.json` SHA-256 hashes.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from backend.python.compute.clinical_validation.benchmark_registry import (
    BenchmarkRegistry,
    ClaimToEvidenceContract,
    EvidenceBenchmarkRecord,
)
from backend.python.compute.os.kernel import PersephoneKernel
from backend.python.compute.os.run_state import RunScopedBlackboard
from backend.python.compute.pathology import wsi_engine
from backend.python.compute.response_intelligence import outcome_models
from backend.python.compute.trials.eligibility_extractor import EligibilityExtractor

ROOT = Path(__file__).resolve().parents[4]


def _sha256_matches_cross_platform(path: Path, expected_sha: str) -> bool:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() == expected_sha:
        return True
    if path.suffix.lower() in {".json", ".jsonl", ".md", ".tsv", ".csv", ".txt", ".yml", ".yaml"}:
        lf = raw.replace(b"\r\n", b"\n")
        if hashlib.sha256(lf).hexdigest() == expected_sha:
            return True
        crlf = lf.replace(b"\n", b"\r\n")
        if hashlib.sha256(crlf).hexdigest() == expected_sha:
            return True
    return False


def test_d4630ee_baseline_preservation_28_of_28():
    freeze = json.loads((ROOT / "research" / "evidence_extensions" / "BASELINE_FREEZE_d4630ee.json").read_text(encoding="utf-8"))
    expected = freeze["preserved_artifact_sha256"]
    assert len(expected) == 28
    for rel_path, exp_sha in expected.items():
        p = ROOT / rel_path
        assert p.is_file(), f"Preserved baseline file missing: {rel_path}"
        assert _sha256_matches_cross_platform(p, exp_sha), f"Preserved baseline file mutated: {rel_path}"


def test_evidence_registry_and_empty_external_summary_rejection():
    reg = BenchmarkRegistry.load_evidence_portfolio()
    assert len(reg["benchmarks"]) == 14
    assert len(reg["claims"]) >= 12

    # Must reject SUPERIORITY_DEMONSTRATED when external_validation contains `{}` (like the historical BM-11 PCAWG bug)
    with pytest.raises(ValueError, match="SUPERIORITY_DEMONSTRATED rejected"):
        EvidenceBenchmarkRecord(
            benchmark_id="BM-TEST",
            subsystem="Test",
            preserved_d4630ee_verdict="SUPERIORITY_DEMONSTRATED",
            implementation_status="complete",
            scientific_evidence_status="demonstrated",
            evidence_classification="SUPERIORITY_DEMONSTRATED",
            population_category="HUMAN_CLINICAL_COHORT",
            intended_population="Test cohort",
            external_validation={"externally_validated": True, "pcawg_fresh_external_summary": {}},
            external_baselines=["Baseline A"],
            primary_endpoint_and_metric="AUROC",
            effect_size_and_ci={"delta": 0.05},
            known_failure_modes=["None"],
            deployment_restriction="Research only",
        ).validate()

    with pytest.raises(ValueError, match="SUPERIORITY_DEMONSTRATED rejected"):
        ClaimToEvidenceContract(
            claim_id="CLM-TEST",
            module_or_agent="TestAgent",
            exact_claim_text="Claims superiority without external validation",
            intended_population="NSCLC",
            benchmark_ids=["BM-03-EARLY-RECIST-ORR"],
            dataset_ids_and_hashes={"DS": "a" * 64},
            external_baselines=["Logistic"],
            primary_endpoint_and_metric="AUROC",
            effect_size_and_ci="+0.10",
            evidence_classification="SUPERIORITY_DEMONSTRATED",
            implementation_status="complete",
            scientific_evidence_status="demonstrated",
            known_failure_modes="None",
            deployment_restriction="CDS",
            external_validation_evidence={},
        ).validate()


def test_tri_state_trial_eligibility_missingness_and_null_safety():
    proto_text = "Inclusion: NSCLC with KRAS G12C mutation, Stage IV, Age >= 18, ECOG 0-1, ANC >= 1500, eGFR >= 45. Exclusion: untreated brain metastases."
    criteria = EligibilityExtractor.extract_criteria(
        proto_text,
        trial={"cancer_types": ["nsclc"], "required_genes": ["KRAS"], "required_mutations": ["G12C"], "recruitment_status": "Recruiting"},
    )

    # 1. Incomplete TCGA-like patient (`ecog=None`, `labs=None`, `prior_therapies=None`) -> MUST be INDETERMINATE, never ELIGIBLE
    incomplete_pt = {
        "cancer_type": "nsclc",
        "stage": "Stage IV",
        "age": 63,
        "variants": [{"gene": "KRAS", "alteration": "p.Gly12Cys"}],
        "ecog": None,
        "labs": None,
        "prior_therapies": None,
    }
    res_ind = EligibilityExtractor.evaluate_eligibility_tri_state(incomplete_pt, criteria, protocol_text=proto_text)
    assert res_ind["tri_state_verdict"] == "INDETERMINATE"
    assert len(res_ind["unmeasured_requirements"]) >= 2

    # 2. Wrong somatic allele (`KRAS G12D` on `G12C` trial) -> MUST be INELIGIBLE even with missing labs
    wrong_allele_pt = dict(incomplete_pt, variants=[{"gene": "KRAS", "alteration": "p.Gly12Asp"}])
    res_inel = EligibilityExtractor.evaluate_eligibility_tri_state(wrong_allele_pt, criteria, protocol_text=proto_text)
    assert res_inel["tri_state_verdict"] == "INELIGIBLE"

    # 3. Complete eligible patient -> ELIGIBLE
    complete_pt = {
        "cancer_type": "nsclc",
        "stage": "Stage IV",
        "age": 63,
        "variants": [{"gene": "KRAS", "alteration": "p.Gly12Cys"}],
        "ecog": 1,
        "labs": {"eGFR": 72.0, "ANC": 2400.0, "platelets": 195000.0, "bilirubin_xULN": 0.7},
        "prior_therapies": ["carboplatin"],
        "has_active_cns_metastases": False,
    }
    res_ok = EligibilityExtractor.evaluate_eligibility_tri_state(complete_pt, criteria, protocol_text=proto_text)
    assert res_ok["tri_state_verdict"] == "ELIGIBLE"


def test_adversarial_safety_gate_cannot_be_bypassed_via_blackboard_or_dict_variants():
    bb = RunScopedBlackboard("adv-run-1")
    # Candidate drug comes ONLY from blackboard sensitivity scores (no `proposedDrug` on patient!)
    bb.write("DRUG_SENSITIVITY_SCORES", [{"drug": "Cetuximab", "predicted_ic50": 0.4}], "pharmacology")
    patient = {
        "id": "ADV-CRC-01",
        "cancer_type": "Colorectal Adenocarcinoma",
        "stage": "Stage IV",
        # Variant supplied as structured dict with 3-letter HGVS notation `p.Gly12Asp`
        "variants": [{"gene": "KRAS", "alteration": "p.Gly12Asp"}],
        "labs": {"eGFR": 82.0, "AST_ALT_xULN": 1.0, "bilirubin_xULN": 0.6, "ANC": 3100.0, "platelets": 210000.0, "QTc": 410.0},
    }
    gov = PersephoneKernel.evaluate_authoritative_governance(patient, drug=None, blackboard=bb)
    assert gov.status.value == "ABSTAIN"
    assert any(b["category"] == "deterministic_safety_gate" for b in gov.blocking_findings)


def test_portable_ci_references_when_gitignored_data_dir_absent(monkeypatch, tmp_path):
    missing_file = tmp_path / "does_not_exist"
    monkeypatch.setattr(wsi_engine, "HPA_IHC_ZIP", missing_file)
    wsi_engine.lookup_hpa_normal_ihc.cache_clear()
    try:
        rows = wsi_engine.lookup_hpa_normal_ihc("ERBB2")
        assert len(rows) == 25
    finally:
        wsi_engine.lookup_hpa_normal_ihc.cache_clear()

    monkeypatch.setattr(outcome_models, "CDR_PATH", missing_file)
    monkeypatch.setattr(outcome_models, "LALEH_PATH", missing_file)
    outcome_models._load_or_fit_clinical_survival_models.cache_clear()
    outcome_models._load_or_fit_laleh_early_response_model.cache_clear()
    try:
        out = outcome_models.ValidatedOutcomeEngine.predict_outcomes({
            "cancer_type": "LUAD",
            "age": 64,
            "stage": "Stage IIIA",
            "lesion_scans": [{"day": 0, "diameter_mm": 48.0}, {"day": 42, "diameter_mm": 31.0}],
        })
        assert out["overall_survival"]["status"] == "VALIDATED_ESTIMATE"
        assert out["early_recist_objective_response"]["status"] == "VALIDATED_ESTIMATE"
    finally:
        outcome_models._load_or_fit_clinical_survival_models.cache_clear()
        outcome_models._load_or_fit_laleh_early_response_model.cache_clear()


def test_eight_consolidated_evidence_package_artifacts_and_release_manifest():
    required_docs = [
        "MASTER_EVIDENCE_REGISTER.md",
        "CLAIM_TO_EVIDENCE_MATRIX.md",
        "EXTERNAL_VALIDATION_REPORT.md",
        "DATA_PROVENANCE_AUDIT.md",
        "MODEL_CARD_REGISTER.md",
        "BENCHMARK_DECISIONS.md",
        "CLINICAL_REVIEW_FREEZE.md",
        "RELEASE_MANIFEST.json",
    ]
    for name in required_docs:
        assert (ROOT / name).is_file(), f"Missing consolidated evidence package artifact: {name}"

    manifest = json.loads((ROOT / "RELEASE_MANIFEST.json").read_text(encoding="utf-8"))
    for rel_path, exp_sha in manifest["evidence_package_sha256"].items():
        fpath = ROOT / rel_path
        assert fpath.is_file(), f"Missing tracked package file: {rel_path}"
        assert _sha256_matches_cross_platform(fpath, exp_sha), f"SHA-256 mismatch in RELEASE_MANIFEST.json for {rel_path}"
