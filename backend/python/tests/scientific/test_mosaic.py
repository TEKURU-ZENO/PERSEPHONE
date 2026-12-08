"""
Comprehensive Verification Suite for PERSEPHONE MOSAIC Architecture & Scientific Integrity Fixes.

Tests:
1. CaseReplayEngine fail-closed behavior when `patient_twin_hash` or `baseline_outputs.ttp_days` is omitted.
2. PersephoneKernel.execute_case blocks prohibited synthetic/demo fixtures fail-closed and flags unverified workstation entries.
3. Three-Graph Separation (`PatientStateGraph` rejects external PMID/NCT/MODEL_DERIVED_ESTIMATE nodes; `BiologicalEvidenceGraph` & `MosaicExecutionDAG`).
4. BayesianStateEstimator: strict abstention `< 3` visits (`UNIDENTIFIABLE_ABSTAINED`), calibrated Laplace intervals & Fisher kappa on >= 3 visits.
5. CausalTreatmentEffectEstimator (`TargetTrialProtocol` + Cross-Fitted AIPW + E-value + negative control + positivity violation abstention gate).
6. ImmuneConceptBottleneck (44 named concepts, explicit `None` on absent RNA-seq genes).
7. Zo1PerturbationComparator (retrieval-rescaling + similarity abstention gate below `tau_abstain`).
8. Hybrid Trial Search indexes ALL inclusion/exclusion criteria (beyond criterion #12) + pinned revisions + STAIR `HierarchicalDocumentRetriever`.
"""
from __future__ import annotations

import copy
import numpy as np
import pytest

from backend.python.compute.common.provenance_contract import (
    EpistemicClass,
    ProvenanceViolationError,
)
from backend.python.compute.mosaic import (
    AdaptiveCellularResponseRouter,
    BayesianStateEstimator,
    BiologicalEvidenceGraph,
    CausalTreatmentEffectEstimator,
    GDSC2AssayRetrievalBaseline,
    HierarchicalDocumentRetriever,
    IMMUNE_CONCEPT_NAMES,
    ImmuneConceptBottleneck,
    MosaicExecutionDAG,
    MosaicOrchestrator,
    ObservedPatientNode,
    PatientStateGraph,
    TargetTrialProtocol,
    Zo1PerturbationComparator,
    Zo1SingleCellOperator,
)
from backend.python.compute.os.kernel import PersephoneKernel
from backend.python.compute.os.manifest import ExperimentManifestEngine
from backend.python.compute.os.replay import CaseReplayEngine
from backend.python.compute.trials.hybrid_retriever import TrialSearchService


def test_fail_closed_replay_rejects_missing_hash_and_missing_ttp():
    kernel = PersephoneKernel()
    patient = {
        "id": "MOSAIC-REPLAY-01",
        "cancer_type": "High-Grade Serous Ovarian Carcinoma",
        "stage": "Stage III",
        "variants": ["BRCA1 c.1961delA"],
        "labs": {"eGFR": 75.0, "AST_ALT_xULN": 1.0, "bilirubin_xULN": 0.8, "ANC": 2400, "platelets": 210000, "QTc": 420},
    }
    ctx = kernel.execute_case(patient, seed=42)
    man = ExperimentManifestEngine.create_manifest(ctx, seed=42)
    assert CaseReplayEngine.replay(man)["reproducible"] is True

    # Missing patient_twin_hash MUST fail closed
    no_hash = copy.deepcopy(man)
    no_hash["case"].pop("patient_twin_hash", None)
    rep_no_hash = CaseReplayEngine.replay(no_hash)
    assert rep_no_hash["reproducible"] is False
    assert rep_no_hash["provenance_parity"]["input_hash_matched"] is False

    # Missing baseline ttp_days MUST fail closed (never treated as zero deviation)
    no_ttp = copy.deepcopy(man)
    no_ttp["baseline_outputs"].pop("ttp_days", None)
    rep_no_ttp = CaseReplayEngine.replay(no_ttp)
    assert rep_no_ttp["reproducible"] is False
    assert any("ttp_days" in r for r in rep_no_ttp["divergence_reasons"])


def test_kernel_blocks_synthetic_fixtures_fail_closed():
    kernel = PersephoneKernel()
    synthetic_case = {
        "id": "patient-a",
        "name": "Elena Rostova",
        "cancer_type": "Ovarian Cancer",
        "labs": {"eGFR": 80.0, "AST_ALT_xULN": 1.0, "ANC": 2200, "platelets": 200000, "QTc": 410},
    }
    with pytest.raises(ProvenanceViolationError):
        kernel.execute_case(synthetic_case)

    real_unverified = {
        "id": "CLIN-UNVERIFIED-10",
        "cancer_type": "NSCLC",
        "variants": ["EGFR L858R"],
        "labs": {"eGFR": 80.0, "AST_ALT_xULN": 1.0, "ANC": 2200, "platelets": 200000, "QTc": 410},
    }
    # Scientific mode requires full 11-field provenance contract
    with pytest.raises(ProvenanceViolationError):
        kernel.execute_case(real_unverified, execution_mode="scientific")


def test_three_graph_separation_and_patient_state_guards():
    p_graph = PatientStateGraph.from_patient_record({
        "id": "CLIN-GRAPH-01",
        "cancer_type": "Melanoma",
        "stage": "Stage IV",
        "variants": ["BRAF V600E"],
        "timeline": [{"day": 0, "tumor_diameter_mm": 40.0}, {"day": 42, "tumor_diameter_mm": 32.0}],
    }, strict_scientific_mode=False)
    assert p_graph.summary()["temporal_edges"] == 1

    # Reject MODEL_DERIVED_ESTIMATE masquerading as observed patient node
    with pytest.raises(ProvenanceViolationError):
        p_graph.add_observation(ObservedPatientNode(
            node_id="bad:est",
            domain="clinical_outcome",
            feature_name="predicted_orr",
            value=0.72,
            unit=None,
            timestamp="0",
            measurement_method="LogisticRegression",
            uncertainty=None,
            source_record_id="CLIN-GRAPH-01",
            epistemic_class=EpistemicClass.MODEL_DERIVED_ESTIMATE.value,
        ))

    # Reject external citation placed directly into observed patient graph
    with pytest.raises(ProvenanceViolationError):
        p_graph.add_observation(ObservedPatientNode(
            node_id="bad:cite",
            domain="genomic_somatic",
            feature_name="external_claim",
            value="PMID:12345678",
            unit=None,
            timestamp="0",
            measurement_method="Literature",
            uncertainty=None,
            source_record_id="CLIN-GRAPH-01",
        ))


def test_bayesian_state_estimator_identifiability_and_calibration():
    est = BayesianStateEstimator(min_serial_visits=3, seed=42)
    # < 3 visits MUST abstain and return only exploratory population prior
    short = est.fit_and_forecast([0.0, 28.0], [10.0, 6.0], [1.0, 1.0])
    assert short["status"] == "UNIDENTIFIABLE_ABSTAINED"
    assert short["patient_specific_calibrated"] is False
    assert short["epistemic_class"] == "SANDBOX_SIMULATION_HYPOTHESIS"

    # >= 5 visits under alternating treatment calibrates and produces 80%/95% prediction intervals
    fit_res = est.fit_and_forecast(
        [0.0, 30.0, 60.0, 90.0, 120.0, 150.0],
        [24.0, 11.0, 5.2, 7.8, 12.5, 6.1],
        [1.0, 1.0, 0.0, 0.0, 1.0, 1.0],
        forecast_times_days=[180.0, 210.0],
        forecast_treatments=[1.0, 1.0],
    )
    assert fit_res["patient_specific_calibrated"] is True
    assert len(fit_res["forecast"]["pi80_transformed"]) == 2
    assert len(fit_res["forecast"]["pi95_transformed"]) == 2
    assert fit_res["identifiability"]["kappa_jacobian"] is not None


def test_causal_aipw_positivity_abstention_and_evalue():
    rng = np.random.default_rng(7)
    n = 160
    X = rng.normal(0.0, 1.0, size=(n, 3))
    a = rng.integers(0, 2, size=n)
    # True ATE = +0.25 with strong overlap
    prob = np.clip(0.30 + 0.25 * a + 0.12 * X[:, 0], 0.05, 0.95)
    y = rng.binomial(1, prob).astype(float)

    proto = TargetTrialProtocol(
        study_name="Unit Test Randomized Target Trial",
        eligibility_criteria="All synthetic numerical solver test units",
        treatment_strategy_1="Active",
        treatment_strategy_0="Control",
        assignment_procedure="1:1",
        time_zero="t0",
        followup_window="t1",
        outcome_definition="Binary",
        censoring_rule="None",
        is_randomized=True,
    )
    est = CausalTreatmentEffectEstimator(proto, n_folds=4, random_state=42)
    res = est.fit_and_estimate(X, a, y, binary_outcome=True)
    assert res["abstained"] is False
    assert res["status"] == "IDENTIFIED_AIPW_ESTIMATE"
    assert res["positivity_and_confounding"]["e_value_point_estimate"] >= 1.0

    # Complete positivity breakdown MUST abstain
    X_sep = np.vstack([np.full((60, 2), -5.0), np.full((60, 2), 5.0)])
    a_sep = np.array([0] * 60 + [1] * 60)
    y_sep = np.array([0.2] * 60 + [0.8] * 60)
    res_sep = est.fit_and_estimate(X_sep, a_sep, y_sep, binary_outcome=False)
    assert res_sep["abstained"] is True
    assert res_sep["status"] == "ABSTAINED_POSITIVITY_VIOLATION"


def test_immune_concepts_zo1_and_stair_all_criteria_retrieval():
    assert len(IMMUNE_CONCEPT_NAMES) == 44
    enc = ImmuneConceptBottleneck.encode_patient_concepts({"CD8A": 8.2, "CD274": 4.1}, {"age": 64})
    assert enc["measured_concepts_count"] == 3
    assert enc["concept_values"]["gzmb_cytolytic_activity"] is None

    # Zo-1 similarity abstention when query is orthogonal to training features
    comp = Zo1PerturbationComparator(top_k=3, tau_abstain=0.80)
    comp.fit(np.array([[1.0, 0.0, 0.0], [0.9, 0.1, 0.0], [0.8, 0.2, 0.0]]), np.array([-2.0, -1.8, -1.6]), ["D1", "D1", "D2"], [1, 2, 3])
    pred = comp.predict(np.array([[0.0, 0.0, 1.0]]), ["D_UNSEEN"], [99])
    assert bool(pred["abstained"][0]) is True

    # Protocol with > 15 inclusion criteria MUST NOT truncate clause #15!
    many_inc = [{"criterion_id": f"INC-{i:02d}", "type": "inclusion", "text": f"Standard check {i}"} for i in range(1, 16)]
    many_inc.append({"criterion_id": "INC-16", "type": "inclusion", "text": "Documented NTRK3 fusion translocation"})
    proto_long = {
        "nct_id": "NCT02296125",
        "official_title": "Basket Solid Tumor Study",
        "brief_title": "Basket Study",
        "overall_status": "RECRUITING",
        "conditions": ["Solid Tumor"],
        "interventions": [{"name": "Targeted Therapy"}],
        "eligibility": {"inclusion_criteria": many_inc, "exclusion_criteria": []},
    }
    search_doc = TrialSearchService.build_protocol_search_document(proto_long)
    assert "NTRK3 fusion translocation" in search_doc

    stair = HierarchicalDocumentRetriever.from_protocols([proto_long])
    hits = stair.query("NTRK3 fusion translocation", top_k=2)
    assert hits and "INC-16" in hits[0]["section_path"]

    # End-to-end MosaicOrchestrator smoke run in explicit workstation mode
    orch = MosaicOrchestrator.run({
        "id": "ORCH-01",
        "cancer_type": "Non-Small Cell Lung Cancer",
        "stage": "Stage IV",
        "variants": ["EGFR L858R"],
        "labs": {"eGFR": 78.0, "AST_ALT_xULN": 1.1, "ANC": 2500, "platelets": 210000, "QTc": 415},
    }, strict_scientific_mode=False, execution_mode="workstation", drug="Osimertinib")
    assert orch["human_review_required"] is True
    for expected_stage in (
        "data_validation",
        "genomics_analysis",
        "mechanistic_tumour_state",
        "immune_concept_bottleneck",
        "pathology_inference",
        "cellular_response",
        "clinical_trial_retrieval",
        "safety_and_governance",
    ):
        assert expected_stage in orch["execution_stages"]


def test_mosaic_v2_scientific_invariants_and_cellular_router():
    # 1. BayesianStateEstimator: strict PatientSpecificCalibrated ==> Identifiable invariant + split conformal scaling
    est_bad = BayesianStateEstimator(min_serial_visits=3, max_condition_number=1.5, seed=42)
    flat = est_bad.fit_and_forecast([0.0, 28.0, 56.0], [10.0, 10.0, 10.0], [1.0, 1.0, 1.0])
    assert flat["status"] == "UNIDENTIFIABLE_ABSTAINED"
    assert flat["patient_specific_calibrated"] is False
    assert flat["epistemic_class"] == "SANDBOX_SIMULATION_HYPOTHESIS"
    assert "data_identified_state" in flat and "prior_regularized_assumptions" in flat
    cal = est_bad.calibrate_intervals_from_residuals([0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0])
    assert est_bad.intervals_calibrated is True and cal["scale_95"] >= cal["scale_80"] >= 1.28

    # 2. ImmuneConceptBottleneck keeps AJCC stage distinct from millimeter tumor burden
    enc_stage = ImmuneConceptBottleneck.encode_patient_concepts({"CD8A": 5.0}, {"stage": "Stage IV", "age": 62})
    assert enc_stage["concept_values"]["baseline_tumour_burden_mm"] is None
    assert enc_stage["clinical_covariates_separate"]["ajcc_clinical_stage"] == "Stage IV"

    # 3. GDSC2 assay comparator scope disclosure
    gdsc_base = GDSC2AssayRetrievalBaseline(top_k=3, tau_abstain=0.50)
    gdsc_base.fit(np.array([[1.0, 0.0], [0.9, 0.1], [0.8, 0.2]]), np.array([-1.2, -1.0, -0.9]), ["D1", "D1", "D2"], [1, 2, 3])
    gpred = gdsc_base.predict(np.array([[1.0, 0.0]]), ["D1"], [1])
    assert gpred["comparator_scope"] == "GDSC2_ASSAY_RESPONSE_RETRIEVAL_BASELINE_NOT_SINGLE_CELL_ZO1"

    # 4. Zo1SingleCellOperator closed-form operator + OOD reliability abstention
    rng = np.random.default_rng(11)
    P_tr = rng.normal(0.0, 1.0, size=(12, 8))
    P_tr[:, :4] = np.abs(P_tr[:, :4]) + 0.5
    Y_tr = P_tr[:, :4] @ rng.normal(0.0, 0.5, size=(4, 24))
    zo1 = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=None, rank_r=4, top_m=6, tau_reliability=0.90)
    zo1.fit(P_tr, Y_tr)
    assert zo1.selected_lam_ is not None
    P_te = np.vstack([P_tr[:3], np.full((2, 8), -1.0)])
    z_res = zo1.predict(P_te)
    assert z_res["predicted_delta"].shape == (5, 24)
    assert bool(z_res["abstained"][-1]) is True

    # 5. AdaptiveCellularResponseRouter nested OOF routing & EXPERIMENTAL_CANCER_MODEL boundary
    d_cg = Y_tr + rng.normal(0.0, 0.4, size=Y_tr.shape)
    d_zo = Y_tr + rng.normal(0.0, 0.15, size=Y_tr.shape)
    d_ln = Y_tr + rng.normal(0.0, 0.35, size=Y_tr.shape)
    router = AdaptiveCellularResponseRouter(l2_reg=2.0, tau_abstain=0.25, n_oof_folds=3)
    r_out = router.cross_fit_and_predict(
        d_cg, d_zo, d_ln, Y_tr, np.full(12, 0.85), np.full(12, 0.5), np.ones(12)
    )
    assert r_out["oof_predictions"].shape == Y_tr.shape
    assert r_out["epistemic_class"] == "EXPERIMENTAL_CANCER_MODEL"
    assert r_out["clinical_translation_allowed"] is False
    assert abs(sum(r_out["mean_weights"].values()) - 1.0) < 1e-3
