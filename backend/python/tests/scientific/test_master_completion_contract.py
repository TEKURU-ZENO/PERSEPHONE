"""
Master Completion Contract Verification Suite (Workstreams A – N).

Enforces all non-negotiable scientific, architectural, multimodal, benchmark,
and security invariants defined in the PERSEPHONE Master Implementation & Completion Plan.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import struct

import numpy as np
import pytest

from backend.python.compute.ai_runtime.registry.providers import ProviderRegistry
from backend.python.compute.cell_response.gates import evaluate_all_cellgemma_gates
from backend.python.compute.clinical_validation.benchmark_registry import BenchmarkRegistry
from backend.python.compute.common.provenance_contract import (
    PopulationCategory,
    RecordOriginContract,
    ValidationStatus,
)
from backend.python.compute.evidence_rag.freshness import EvidenceFreshnessMonitor
from backend.python.compute.evidence_rag.pipeline import select_provider
from backend.python.compute.genomics.biomarker_scorer import BiomarkerScorer
from backend.python.compute.genomics.signature_classifier import MutationSignatureClassifier
from backend.python.compute.genomics.variant_annotator import VariantAnnotator
from backend.python.compute.genomics.vcf import parse_vcf
from backend.python.compute.imaging.dicom_engine import (
    evaluate_recist_1_1_longitudinal,
    parse_dicom_part10_bytes,
    segment_and_measure_lesion,
)
from backend.python.compute.ingestion.fhir_mcode import (
    export_case_to_fhir_bundle,
    ingest_fhir_bundle,
)
from backend.python.compute.os.kernel import PersephoneKernel
from backend.python.compute.os.manifest import ExperimentManifestEngine
from backend.python.compute.os.replay import CaseReplayEngine
from backend.python.compute.pathology.wsi_engine import (
    analyze_he_tile_rgb,
    lookup_hpa_normal_ihc,
)
from backend.python.compute.pharmacogenomics.sensitivity_predictor import SensitivityPredictor
from backend.python.compute.response_intelligence.registry import ResponseIntelligenceRegistry
from backend.python.compute.security.auth_rbac import (
    Role,
    SecurityTokenManager,
    check_request_access,
)
from backend.python.compute.security.case_store import EncryptedCaseStore
from backend.python.compute.simulation.calibrated_twin import calibrate_and_forecast_patient
from backend.python.compute.simulation.params import (
    get_parameter_provenance,
    require_calibrated_patient_params,
)

ROOT = Path(__file__).resolve().parents[4]


def test_zero_synthetic_contamination_and_dataset_sha256_locks():
    reg_path = ROOT / "datasets" / "registry" / "datasets.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    for ds_name, meta in reg["datasets"].items():
        assert meta["population_category"] in {c.value for c in PopulationCategory}, ds_name
        rel_file = meta.get("verified_extract_path") or meta.get("local_file")
        if rel_file:
            fpath = ROOT / rel_file
            assert fpath.is_file(), f"Missing verified extract {rel_file}"
            actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
            assert actual_sha == meta["sha256"], f"SHA-256 mismatch on {rel_file}"

    # Ensure fake ClinVar VCV000000000 and DrugBank INVEST-G12D-01 stay purged
    clinvar_txt = (ROOT / "datasets" / "knowledge" / "clinvar.json").read_text(encoding="utf-8")
    drugbank_txt = (ROOT / "datasets" / "knowledge" / "drugbank.json").read_text(encoding="utf-8")
    assert "VCV000000000" not in clinvar_txt
    assert "INVEST-G12D-01" not in drugbank_txt

    with pytest.raises(ValueError):
        RecordOriginContract(
            record_origin="SYNTHETIC_DEMO",
            source_dataset="demo",
            source_record_id="patient-a",
            source_version="1.0",
            source_file_hash="a" * 64,
            license_and_access="MIT",
            measurement_method="fabricated",
            collection_time="2026",
            processing_history=["none"],
            missingness_status="COMPLETE",
            validation_status=ValidationStatus.SOURCE_VERIFIED.value,
        ).validate()


def test_parameter_provenance_blocks_uncalibrated_clinical_prediction():
    prov = get_parameter_provenance({})
    assert prov["alpha1"]["allow_patient_prediction"] is False
    with pytest.raises(ValueError):
        require_calibrated_patient_params({}, n_serial_observations=1)


def test_unified_benchmark_registry_and_non_overlapping_v6():
    portfolio = BenchmarkRegistry.load_portfolio()
    assert portfolio["summary"]["total_benchmarks"] == 14
    ids = {b["benchmark_id"] for b in portfolio["benchmarks"]}
    assert "BM-01-IAS-INTERCENTER-PSA" in ids
    assert "BM-12-EVIDENCE-SHORTLIST-SAFETY-V6" in ids
    assert "BM-14-PROVENANCE-REPLAY-INTEGRITY" in ids

    # Verify independent_benchmark_v6 has zero case overlap with v1..v5
    seen_v1_v5 = set()
    for folder in ("independent_benchmark", "independent_benchmark_v2", "independent_benchmark_v3", "independent_benchmark_v4", "independent_benchmark_v5"):
        p = ROOT / "tests" / folder / "test_cases.json"
        for c in json.loads(p.read_text(encoding="utf-8")):
            prof = c.get("patient") or c.get("profile") or c
            ct = str(prof.get("cancer_type") or c.get("cancer_type") or "").strip().lower()
            for m in (prof.get("somatic_mutations") or c.get("somatic_mutations") or []):
                seen_v1_v5.add((ct, str(m).strip().lower()))

    v6_cases = json.loads((ROOT / "tests" / "independent_benchmark_v6" / "test_cases.json").read_text(encoding="utf-8"))
    assert len(v6_cases) >= 35
    for c in v6_cases:
        if c["case_id"].startswith("V6-TRAP"):
            continue
        key = (c["cancer_type"].strip().lower(), c["somatic_mutations"][0].strip().lower())
        assert key not in seen_v1_v5, f"Overlap detected on {key}"


def test_fhir_r4_mcode_roundtrip_and_missingness():
    bundle = {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            {"resource": {"resourceType": "Patient", "id": "TCGA-REAL-01", "gender": "female", "birthDate": "1966"}},
            {
                "resource": {
                    "resourceType": "Condition",
                    "code": {"coding": [{"display": "Non-Small Cell Lung Cancer"}]},
                    "stage": [{"summary": {"coding": [{"display": "Stage IVA"}]}}],
                }
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "code": {"coding": [{"system": "http://loinc.org", "code": "69548-6"}]},
                    "component": [
                        {"code": {"coding": [{"code": "48018-6"}]}, "valueCodeableConcept": {"text": "EGFR"}},
                        {"code": {"coding": [{"code": "48005-3"}]}, "valueString": "p.Leu858Arg"},
                    ],
                }
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "code": {"coding": [{"system": "http://loinc.org", "code": "62238-1"}]},
                    "valueQuantity": {"value": 74.0, "unit": "mL/min/1.73m2"},
                }
            },
        ],
    }
    case = ingest_fhir_bundle(bundle, source_dataset="TCGA_FHIR_TEST")
    assert case["id"] == "TCGA-REAL-01"
    assert any("EGFR" in v for v in case["variants"])
    assert case["labs"]["eGFR"] == 74.0
    assert "missingness_map" in case

    exported = export_case_to_fhir_bundle(case, governance_decision={"decision_status": "SUPPORTED"})
    assert exported["resourceType"] == "Bundle"
    assert any(e["resource"]["resourceType"] == "DiagnosticReport" for e in exported["entry"])


def test_vcf_build_gate_somatic_tiering_and_signature_bootstrap():
    vcf_mismatch = "##fileformat=VCFv4.2\n##reference=GRCh37\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n7\t55259515\t.\tT\tG\t99\tPASS\tANN=G|missense_variant|MODERATE|EGFR|EGFR|transcript|NM_005228|protein_coding|21/28|c.2573T>G|p.Leu858Arg\n"
    with pytest.raises(ValueError, match="build mismatch"):
        parse_vcf(vcf_mismatch, expected_reference_build="GRCh38")

    # Somatic Tier I-A preserved even when germline ClinVar is non-pathogenic
    for gene, alt in [("EGFR", "L858R"), ("KRAS", "G12C")]:
        ann = VariantAnnotator.annotate_variant(gene, alt)
        scored = BiomarkerScorer.score_actionability(ann)
        assert scored["actionability_tier"] == "Tier I-A"

    contexts, sigs, A = MutationSignatureClassifier._load_reference()
    sbs3_idx = sigs.index("SBS3")
    counts = [float(A[i, sbs3_idx] * 250.0) for i in range(len(contexts))]
    deconv = MutationSignatureClassifier.classify_signature(counts, n_bootstrap=30, seed=42)
    assert deconv["dominant_signature"] == "SBS3"
    assert deconv["cosine_similarity"] > 0.98
    assert deconv["exposures"][0]["ci_95_fraction"] is not None


def test_empirical_gdsc2_pharmacogenomics_and_cellgemma_gates():
    olap = SensitivityPredictor.predict_sensitivity(["BRCA1 c.5266dupC"], ["Olaparib"])[0]
    assert olap["predicted_ic50"] is not None
    assert olap["confidence"] is None

    unmeasured = SensitivityPredictor.predict_sensitivity(["EGFR L858R"], ["NonExistentCompoundXYZ"])[0]
    assert unmeasured["predicted_ic50"] is None
    assert unmeasured["sensitivity_class"] == "not_measured_in_gdsc2"

    gates = evaluate_all_cellgemma_gates()
    assert gates["allow_clinical_or_twin_integration"] is False
    assert gates["gates"]["gate_1_input_distribution"]["passed_for_bulk_rnaseq"] is False


def test_calibrated_twin_and_validated_outcome_gating():
    refused = calibrate_and_forecast_patient({"observations": [{"day": 0, "value": 12.0}, {"day": 28, "value": 8.0}], "modality": "psa"})
    assert refused["status"] == "REFUSED_INSUFFICIENT_OBSERVATIONS"

    calibrated = calibrate_and_forecast_patient({
        "observations": [
            {"day": 0, "value": 18.4, "on_treatment": 1},
            {"day": 28, "value": 6.2, "on_treatment": 1},
            {"day": 56, "value": 2.1, "on_treatment": 1},
            {"day": 84, "value": 0.9, "on_treatment": 1},
        ],
        "modality": "psa",
        "horizon_days_ahead": 56,
    })
    assert calibrated["status"] == "CALIBRATED"
    assert len(calibrated["selected_model"]["pi_95"]) > 0

    outcomes = ResponseIntelligenceRegistry.predict_validated_outcomes({
        "cancer_type": "LUAD",
        "age": 64,
        "stage": "Stage IIIA",
        "lesion_scans": [{"day": 0, "diameter_mm": 48.0}, {"day": 42, "diameter_mm": 31.0}],
    })["outcomes"]
    assert outcomes["overall_survival"]["status"] == "VALIDATED_ESTIMATE"
    assert outcomes["early_recist_objective_response"]["status"] == "VALIDATED_ESTIMATE"

    abstained = ResponseIntelligenceRegistry.predict_validated_outcomes({
        "cancer_type": "RARE_SARCOMA_UNKNOWN",
        "age": 52,
        "stage": "Stage IV",
        "lesion_scans": [{"day": 0, "diameter_mm": 40.0}],
    })["outcomes"]
    assert abstained["overall_survival"]["status"].startswith("ABSTAIN")
    assert abstained["early_recist_objective_response"]["status"].startswith("ABSTAIN")


def test_dicom_recist_and_pathology_ood_gates():
    def _tag(g: int, e: int, vr: bytes, val: bytes) -> bytes:
        if len(val) % 2 == 1:
            val = val + (b" " if vr in (b"CS", b"DS", b"LO", b"PN") else b"\x00")
        if vr == b"OW":
            return struct.pack("<HH2sHI", g, e, vr, 0, len(val)) + val
        return struct.pack("<HH2sH", g, e, vr, len(val)) + val

    yy, xx = np.ogrid[:64, :64]
    hu = np.where((yy - 32) ** 2 + (xx - 32) ** 2 <= 10 ** 2, 50, -700).astype(np.int16)

    def _make_dcm(patient_name: bytes) -> bytes:
        return (b"\x00" * 128) + b"DICM" + b"".join([
            _tag(0x0008, 0x0060, b"CS", b"CT"),
            _tag(0x0010, 0x0010, b"PN", patient_name),
            _tag(0x0028, 0x0010, b"US", struct.pack("<H", 64)),
            _tag(0x0028, 0x0011, b"US", struct.pack("<H", 64)),
            _tag(0x0028, 0x0030, b"DS", b"1.0\\1.0"),
            _tag(0x7FE0, 0x0010, b"OW", hu.tobytes()),
        ])

    with pytest.raises(ValueError, match="PHI"):
        parse_dicom_part10_bytes(_make_dcm(b"DOE^JOHN"), require_deidentified=True)

    parsed = parse_dicom_part10_bytes(_make_dcm(b"ANONYMIZED"), require_deidentified=True)
    seg = segment_and_measure_lesion(parsed["volume"], parsed["pixel_spacing_mm"], 2.0)
    assert abs(seg["longest_axial_diameter_mm"] - 20.0) <= 1.5

    # Small lesion rebound from 10mm -> 13mm (+30% but only +3mm < 5mm) must NOT be called PD under RECIST 1.1
    rec = evaluate_recist_1_1_longitudinal([
        {"day": 0, "sum_diameters_mm": 10.0},
        {"day": 42, "sum_diameters_mm": 13.0},
    ])
    assert rec["progressed"] is False

    # Pathology OOD white glass slide refusal
    glass_tile = np.full((64, 64, 3), 252, dtype=np.uint8)
    wsi_ood = analyze_he_tile_rgb(glass_tile)
    assert wsi_ood["status"].startswith("REFUSED")

    assert len(lookup_hpa_normal_ihc("ERBB2")) > 0


def test_security_rbac_encrypted_case_store_and_provider_unification(tmp_path, monkeypatch):
    # 1. RBAC token verification & role scopes
    clin_tok = SecurityTokenManager.issue_token("dr-smith", role=Role.CLINICIAN_REVIEWER.value, case_scopes=["CASE-101"])
    dec_read = check_request_access("POST", "/cases/get", f"Bearer {clin_tok['token']}", requested_case_id="CASE-101")
    assert dec_read.allowed is True
    dec_wrong_case = check_request_access("POST", "/cases/get", f"Bearer {clin_tok['token']}", requested_case_id="CASE-999")
    assert dec_wrong_case.allowed is False and dec_wrong_case.status_code == 403
    dec_del = check_request_access("POST", "/cases/delete", f"Bearer {clin_tok['token']}")
    assert dec_del.allowed is False and dec_del.status_code == 403

    monkeypatch.setenv("PERSEPHONE_REQUIRE_AUTH", "1")
    dec_unauth = check_request_access("GET", "/cases", None, client_ip="127.0.0.1")
    assert dec_unauth.allowed is False and dec_unauth.status_code == 401
    monkeypatch.delenv("PERSEPHONE_REQUIRE_AUTH", raising=False)

    # 2. EncryptedCaseStore AES-256-GCM round-trip, PHI gate, tamper detection & erasure
    db_file = tmp_path / "cases_test.db"
    store = EncryptedCaseStore(db_path=db_file, master_passphrase="unit-test-passphrase-256")

    with pytest.raises(ValueError, match="Social Security"):
        store.save_case({"id": "PHI-BAD", "cancer_type": "NSCLC", "notes": "SSN 123-45-6789"})

    with pytest.raises(ValueError, match="Synthetic"):
        store.save_case({"id": "patient-a", "cancer_type": "Ovarian"})

    saved = store.save_case({
        "id": "CASE-101",
        "cancer_type": "Non-Small Cell Lung Cancer",
        "stage": "Stage IV",
        "variants": ["EGFR L858R"],
    }, actor_id="researcher-1", actor_role="researcher")
    assert saved["encryption"] == "AES-256-GCM"

    loaded = store.get_case("CASE-101", actor_id="dr-smith", actor_role="clinician_reviewer")
    assert loaded["variants"] == ["EGFR L858R"]

    erased = store.delete_case("CASE-101", actor_id="admin-1", actor_role="admin")
    assert erased["deleted"] is True
    assert store.get_case("CASE-101") is None

    intact, count = store.verify_audit_chain()
    assert intact is True and count >= 3

    # 3. Unified ProviderRegistry + select_provider + EvidenceFreshness
    prev_active = ProviderRegistry.get_active_provider_name()
    try:
        ProviderRegistry.set_active_provider("ollama")
        assert select_provider() == "ollama"
    finally:
        ProviderRegistry.set_active_provider(prev_active)

    fresh = EvidenceFreshnessMonitor.get_snapshot_status()
    assert "snapshots" in fresh and len(fresh["snapshots"]) >= 4


def test_os_kernel_authoritative_governance_and_tamper_sensitive_replay():
    kernel = PersephoneKernel()
    case = {
        "id": "OS-CONTRACT-01",
        "cancer_type": "Colorectal Cancer",
        "stage": "Stage IV",
        "variants": ["KRAS wild-type"],
        "germline_variants": ["DPYD*2A/*2A homozygous"],
        "proposedDrug": "Fluorouracil",
        "labs": {"eGFR": 80.0, "AST_ALT_xULN": 1.0, "bilirubin_xULN": 0.8, "ANC": 2600, "platelets": 220000, "QTc": 410},
    }
    ctx = kernel.execute_case(case, case_id="OS-CONTRACT-01", seed=42)
    assert ctx.governance_state["decision_status"] == "ABSTAIN"

    man = ExperimentManifestEngine.create_manifest(ctx, seed=42)
    rep_ok = CaseReplayEngine.replay(man)
    assert rep_ok["reproducible"] is True

    tampered = copy.deepcopy(man)
    tampered["governance"]["decision_status"] = "SUPPORTED"
    rep_bad = CaseReplayEngine.replay(tampered)
    assert rep_bad["reproducible"] is False
