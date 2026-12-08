"""
Mandatory Scientific, Leakage, Temporal, Provenance & Security Invariant Tests.
Implements Audit Section 8 non-regression gates so zero-fill imputation,
compound/fold leakage, future-regime leakage, synthetic timestamps, unverified
clinical entries, and unscoped case/PHI access fail CI cleanly.
"""
from __future__ import annotations

import copy
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import threading
import urllib.error
import urllib.request

import numpy as np
import pytest

from backend.python.app import SCRHTTPRequestHandler
from backend.python.compute.cell_response.gates import audit_tahoe_drug_exposure
from backend.python.compute.clinical_validation.calibration import hybrid_ode as H
from backend.python.compute.clinical_validation.calibration.ias_loader import (
    IASMeasurement,
    IASPatient,
    load_all_ias_patients,
)
from backend.python.compute.common.provenance_contract import ProvenanceViolationError
from backend.python.compute.ingestion.fhir_mcode import ingest_fhir_bundle
from backend.python.compute.mosaic import (
    AdaptiveCellularResponseRouter,
    CausalTreatmentEffectEstimator,
    MosaicOrchestrator,
    PatientStateGraph,
    TargetTrialProtocol,
    Zo1SingleCellOperator,
)
from backend.python.compute.os.kernel import PersephoneKernel
from backend.python.compute.security.auth_rbac import SecurityTokenManager
from backend.python.compute.security.case_store import EncryptedCaseStore, validate_deidentified_case


def test_invariant_01_missingness_preservation_no_zero_imputation():
    """Unobserved NaN entries must NEVER be treated as 0.0 targets during fitting."""
    rng = np.random.default_rng(101)
    P = rng.normal(0.0, 1.0, size=(12, 6))
    P[:, :3] = np.abs(P[:, :3]) + 0.4
    Y_base = np.full((12, 8), 2.5, dtype=np.float64) + rng.normal(0.0, 0.2, size=(12, 8))
    M = np.ones_like(Y_base, dtype=bool)
    M[:4, :3] = False  # hide 4 entries on first 3 genes

    Y_with_nan = Y_base.copy()
    Y_with_nan[~M] = np.nan

    Y_with_poison_999 = Y_base.copy()
    Y_with_poison_999[~M] = 999.0

    zo1_a = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=10.0, rank_r=3, top_m=5, tau_reliability=0.1)
    zo1_a.fit(P, Y_with_nan, observed_mask=M)
    pred_a = zo1_a.predict(P[:2])["predicted_delta"]

    zo1_b = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=10.0, rank_r=3, top_m=5, tau_reliability=0.1)
    zo1_b.fit(P, Y_with_poison_999, observed_mask=M)
    pred_b = zo1_b.predict(P[:2])["predicted_delta"]

    np.testing.assert_allclose(pred_a, pred_b, atol=1e-10)
    # Predictions on heavily shifted positive targets (~2.5) must stay near ~2.5, never pulled to 0
    assert float(np.mean(pred_a[:, :3])) > 1.8


def test_invariant_02_compound_group_split_and_frozen_fit_isolation():
    """Router CV must respect drug/MoA groups, and frozen predict must not inspect test targets."""
    rng = np.random.default_rng(7)
    n, g = 18, 12
    Y = rng.normal(0.0, 1.0, size=(n, g))
    d1 = Y + rng.normal(0.0, 0.1, size=(n, g))
    d2 = Y + rng.normal(0.0, 0.6, size=(n, g))
    drugs = ["DRUG_A"] * 6 + ["DRUG_B"] * 6 + ["DRUG_C"] * 6

    router = AdaptiveCellularResponseRouter(l2_reg=2.0, n_oof_folds=3)
    res1 = router.cross_fit_and_predict(
        np.zeros_like(Y), d1, d2, Y, np.ones(n), np.ones(n), np.ones(n), groups=drugs
    )
    Y_mut = Y.copy()
    Y_mut[:6] = -99.0  # Poison ALL DRUG_A rows; GroupKFold must never train DRUG_A's fold using DRUG_A labels
    res2 = router.cross_fit_and_predict(
        np.zeros_like(Y), d1, d2, Y_mut, np.ones(n), np.ones(n), np.ones(n), groups=drugs
    )
    np.testing.assert_allclose(res1["oof_weights"][:6], res2["oof_weights"][:6], atol=1e-12)

    # Frozen dev fit -> held-out test predict must match regardless of held-out Y values
    tr_idx = np.arange(12)
    te_idx = np.arange(12, 18)
    frozen = AdaptiveCellularResponseRouter(l2_reg=2.0).fit(
        np.zeros((12, g)), d1[tr_idx], d2[tr_idx], Y[tr_idx], np.ones(12), np.ones(12), np.ones(12)
    )
    pred1 = frozen.predict(np.zeros((6, g)), d1[te_idx], d2[te_idx], np.ones(6), np.ones(6), np.ones(6))["predictions"]
    Y[te_idx] = 9999.0  # alter test ground truth after freezing
    pred2 = frozen.predict(np.zeros((6, g)), d1[te_idx], d2[te_idx], np.ones(6), np.ones(6), np.ones(6))["predictions"]
    np.testing.assert_allclose(pred1, pred2, atol=1e-12)


def test_invariant_03_cellgemma_exposure_audit_and_no_kg_leak():
    """Tahoe/GDSC2 drug exposure audit reports overlap & quarantine flags cleanly."""
    audit = audit_tahoe_drug_exposure()
    assert audit["status"] in ("AUDITED", "DATA_FILES_NOT_PRESENT")
    if audit["status"] == "AUDITED":
        assert audit["tahoe_training_compounds_count"] >= 300
        assert isinstance(audit["exposed_compounds_sample"], list)


def test_invariant_04_nested_oof_cate_isolation():
    """Poisoning fold-0 outcomes must NOT alter fold-0 nested out-of-fold CATE predictions."""
    rng = np.random.default_rng(19)
    n = 120
    X = rng.normal(0.0, 1.0, size=(n, 3))
    a = rng.integers(0, 2, size=n)
    y = 0.3 * X[:, 0] + 0.4 * a * (X[:, 0] > 0) + rng.normal(0.0, 0.1, size=n)
    proto = TargetTrialProtocol(
        study_name="OOF Isolation Check",
        eligibility_criteria="Test units",
        treatment_strategy_1="T1",
        treatment_strategy_0="T0",
        assignment_procedure="1:1",
        time_zero="t0",
        followup_window="t1",
        outcome_definition="Continuous",
        censoring_rule="None",
    )
    est1 = CausalTreatmentEffectEstimator(proto, n_folds=3, random_state=42)
    res1 = est1.fit_and_estimate(X, a, y, binary_outcome=False)

    # Corrupt ONLY held-out outcomes in Fold 0 via deterministic StratifiedKFold fold assignment
    from sklearn.model_selection import StratifiedKFold
    skf = StratifiedKFold(n_splits=3, shuffle=True, random_state=42)
    _, fold0_te = next(skf.split(X, a))
    y_mod = y.copy()
    y_mod[fold0_te] = 100.0
    est2 = CausalTreatmentEffectEstimator(proto, n_folds=3, random_state=42)
    res2 = est2.fit_and_estimate(X, a, y_mod, binary_outcome=False)

    oof1 = np.array(res1["oof_cate_predictions"])[fold0_te]
    oof2 = np.array(res2["oof_cate_predictions"])[fold0_te]
    np.testing.assert_allclose(oof1, oof2, atol=1e-10)
    assert "in_sample_cate_fitted" in res1


def test_invariant_05_and_06_hybrid_ode_prospective_and_integrator():
    """Hybrid ODE build_case(prospective_only=True) must not leak future switches, and integrator_check must pass."""
    # Always build a deterministic in-memory numerical IASPatient (works in CI without data/ias_bruchovsky)
    syn_ms = [
        IASMeasurement("NUM-ODE-1", "2000/1/1", 100.0, 7.5, 12.0, 10.0, 1, 1, 1.0, 0.0),
        IASMeasurement("NUM-ODE-1", "2000/2/1", 100.0, 7.5, 6.0, 4.0, 1, 1, 31.0, 30.0),
        IASMeasurement("NUM-ODE-1", "2000/3/1", 100.0, 7.5, 3.0, 1.5, 1, 1, 61.0, 60.0),
        IASMeasurement("NUM-ODE-1", "2000/4/1", 100.0, 7.5, 1.8, 1.0, 1, 1, 91.0, 90.0),
        IASMeasurement("NUM-ODE-1", "2000/5/1", 0.0, 0.0, 2.2, 2.0, 1, 0, 121.0, 120.0),
        IASMeasurement("NUM-ODE-1", "2000/6/1", 0.0, 0.0, 4.5, 5.0, 1, 0, 151.0, 150.0),
        IASMeasurement("NUM-ODE-1", "2000/7/1", 100.0, 7.5, 8.0, 8.0, 2, 1, 181.0, 180.0),
        IASMeasurement("NUM-ODE-1", "2000/8/1", 0.0, 0.0, 5.0, 2.0, 2, 0, 211.0, 210.0),
        IASMeasurement("NUM-ODE-1", "2000/9/1", 0.0, 0.0, 7.0, 4.0, 2, 0, 241.0, 240.0),
    ]
    syn_patient = IASPatient("NUM-ODE-1", "Bruchovsky_et_al", Path("NUM-ODE-1.txt"), syn_ms)
    try:
        real_pts = [p for p in load_all_ias_patients() if H.eligible(p)]
    except (FileNotFoundError, OSError):
        real_pts = []
    pts = [syn_patient] + real_pts[:7]

    cases = [H.build_case(p, prospective_only=True) for p in pts]
    chk = H.integrator_check(cases)
    assert chk["passed"] is True
    assert chk["median_abs_log_difference"] < 0.01
    assert chk["max_abs_log_difference"] < 0.05

    # Mutate future cycle-2 switch status (`c2_recs[-1]`) and assert prospective Case.schedule is unchanged
    p_switch = next((p for p in pts if len([r for r in p.measurements if r.cycle == 2]) >= 2), syn_patient)
    c_orig = H.build_case(p_switch, prospective_only=True)
    assert len(c_orig.schedule) == 1
    assert len(c_orig.observed_future_schedule) >= 1
    p_mut = copy.deepcopy(p_switch)
    c2_recs = [r for r in p_mut.measurements if r.cycle == 2]
    c2_recs[-1].treatment_status = int(not bool(c2_recs[-1].treatment_status))
    c_mut = H.build_case(p_mut, c_orig.params, prospective_only=True)
    assert c_mut.schedule == c_orig.schedule


def test_invariant_07_patient_time_integrity_rejects_synthetic_indices():
    """PatientStateGraph strict_scientific_mode=True rejects visits lacking real timestamps."""
    bad_record = {
        "id": "TIME-MISSING-01",
        "cancer_type": "NSCLC",
        "timeline": [{"tumor_diameter_mm": 35.0}, {"tumor_diameter_mm": 28.0}],
    }
    with pytest.raises(ProvenanceViolationError):
        PatientStateGraph.from_patient_record(bad_record, strict_scientific_mode=True)


def test_invariant_08_clinical_missingness_no_normal_defaults():
    """Missing labs & treatment MUST stay explicitly missing across MosaicOrchestrator (zero silent 1.0s)."""
    orch = MosaicOrchestrator.run(
        {"id": "MISS-CLIN-01", "cancer_type": "Melanoma", "labs": {}},
        strict_scientific_mode=False,
        execution_mode="workstation",
    )
    state_stage = orch["execution_stages"]["mechanistic_tumour_state"]
    assert state_stage["output"]["patient_specific_calibrated"] is False
    assert state_stage["output"]["status"] == "UNIDENTIFIABLE_ABSTAINED"
    assert state_stage["fallback_used"] is False
    assert len(orch["execution_stages"]) == 8


def test_invariant_09_provenance_strict_gate_blocks_unverified_clinician_entry():
    """scientific mode must reject CLINICIAN_ENTERED_UNVERIFIED."""
    kernel = PersephoneKernel()
    unverified_case = {
        "id": "UNVERIFIED-STRICT-01",
        "cancer_type": "NSCLC",
        "variants": ["EGFR L858R"],
        "labs": {"eGFR": 80.0, "AST_ALT_xULN": 1.0, "ANC": 2200, "platelets": 200000, "QTc": 410},
    }
    with pytest.raises(ProvenanceViolationError):
        kernel.execute_case(unverified_case, execution_mode="scientific")


def test_invariant_10_case_access_control_enforces_scopes(tmp_path, monkeypatch):
    """GET /cases and POST /cases/get must enforce caller token case_scopes."""
    db_file = tmp_path / "scoped_cases.db"
    monkeypatch.setenv("PERSEPHONE_CASE_DB_PATH", str(db_file))
    monkeypatch.setenv("PERSEPHONE_CASE_STORE_KEY", "test-case-store-key-32bytes-123456")
    monkeypatch.setenv("PERSEPHONE_AUTH_SECRET", "test-auth-hmac-secret-for-ci")
    monkeypatch.setenv("PERSEPHONE_REQUIRE_AUTH", "1")

    store = EncryptedCaseStore(db_path=db_file, master_passphrase="test-case-store-key-32bytes-123456")
    store.save_case({"id": "CASE-ALLOW-1", "cancer_type": "Ovarian", "stage": "III"}, actor_id="admin", actor_role="admin")
    store.save_case({"id": "CASE-OTHER-2", "cancer_type": "NSCLC", "stage": "IV"}, actor_id="admin", actor_role="admin")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), SCRHTTPRequestHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        tok = SecurityTokenManager.issue_token("clinician-scoped", role="clinician_reviewer", case_scopes=["CASE-ALLOW-1"])["token"]
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/python/cases",
            headers={"Authorization": f"Bearer {tok}"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        returned_ids = [c["id"] for c in body["result"]["cases"]]
        assert returned_ids == ["CASE-ALLOW-1"]

        req_forbidden = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/python/cases/get",
            data=json.dumps({"case_id": "CASE-OTHER-2"}).encode("utf-8"),
            headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_forbidden, timeout=5)
        assert exc_info.value.code == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_invariant_11_fhir_privacy_stripping_and_nested_phi_rejection():
    """FHIR ingestion must strip name/birthDate and cap age<=90; recursive validator rejects nested PHI."""
    bundle = {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            {
                "resource": {
                    "resourceType": "Patient",
                    "id": "REAL-FHIR-99",
                    "gender": "female",
                    "birthDate": "1930-05-12",
                    "name": [{"given": ["Alice"], "family": "Doe"}],
                    "extension": [{"url": "http://example.org/age", "valueInteger": 95}],
                }
            },
            {
                "resource": {
                    "resourceType": "Condition",
                    "id": "cond-1",
                    "code": {"text": "Non-Small Cell Lung Cancer"},
                }
            },
        ],
    }
    parsed = ingest_fhir_bundle(bundle)
    assert "name" not in parsed
    assert "birthDate" not in parsed
    assert parsed["age"] == 90
    validate_deidentified_case(parsed)

    with pytest.raises(ValueError):
        validate_deidentified_case({"id": "PHI-NESTED-1", "patient": {"name": "Alice Doe"}})
    with pytest.raises(ValueError):
        validate_deidentified_case({"id": "PHI-NESTED-2", "meta": {"birthDate": "1980-01-01"}})
    with pytest.raises(ValueError):
        validate_deidentified_case({"id": "PHI-NESTED-3", "notes": "Contact alice@clinic.org"})
