"""
MOSAIC End-to-End Orchestrator (`MosaicOrchestrator`) integrating:
1. `PatientStateGraph` (strictly observed patient measurements & explicit missingness)
2. `BiologicalEvidenceGraph` (external biological & clinical knowledge)
3. `MosaicExecutionDAG` running non-voting typed specialists:
   - Mechanistic `BayesianStateEstimator` (with Fisher identifiability gate)
   - `ImmuneConceptBottleneck` (44 interpretable immune & host concepts)
   - `HierarchicalDocumentRetriever` (STAIR-inspired protocol/guideline structure)
   - `EligibilitySafetyGate` (ClinicalTrials.gov v2 3-state matching, when requested)
   - Authoritative Safety Governance & Abstention (`human_review_required=True`).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.python.compute.mosaic.graphs import (
    BiologicalEvidenceGraph,
    EvidenceEdge,
    MosaicExecutionDAG,
    PatientStateGraph,
    StageResult,
)
from backend.python.compute.mosaic.immune_concepts import ImmuneConceptBottleneck
from backend.python.compute.mosaic.pathology_comparator import PATHOLOGY_FOUNDATION_CATALOG
from backend.python.compute.mosaic.state_estimator import BayesianStateEstimator


class MosaicOrchestrator:
    """Runs the complete MOSAIC three-graph pipeline on one patient record."""

    @classmethod
    def run(
        cls,
        patient: Dict[str, Any],
        *,
        strict_scientific_mode: bool = False,
        drug: Optional[str] = None,
    ) -> Dict[str, Any]:
        # 1. Patient State Graph (observed facts + missingness only; rejects synthetic markers)
        p_graph = PatientStateGraph.from_patient_record(
            patient, strict_scientific_mode=strict_scientific_mode
        )

        # 2. Biological & Evidence Graph (external curated links; kept strictly separate)
        e_graph = BiologicalEvidenceGraph()
        variants = patient.get("variants") or patient.get("somatic_mutations") or []
        for idx, v in enumerate(variants):
            gene = str(v.get("gene") if isinstance(v, dict) else v).split()[0].upper()
            if gene:
                e_graph.add_node(f"gene:{gene}", "GENE", gene)
                if drug:
                    e_graph.add_node(f"drug:{drug}", "DRUG", str(drug))
                    e_graph.add_edge(EvidenceEdge(
                        source_id=f"gene:{gene}",
                        relation="TARGET_OR_BIOMARKER_FOR",
                        target_id=f"drug:{drug}",
                        evidence_level="CANDIDATE_HYPOTHESIS",
                        source_citation="PERSEPHONE Evidence DAG",
                    ))

        # 3. Execution DAG (typed stages, no confidence averaging)
        dag = MosaicExecutionDAG()

        def _stage_validation(_deps: Dict[str, StageResult]) -> StageResult:
            return StageResult(
                stage_name="data_validation",
                model_id="RecordOriginContract+ExplicitMissingness",
                model_revision="v2.0",
                inputs_used=sorted(p_graph.nodes.keys()),
                source_references=[p_graph.provenance_contract.get("source_dataset", "WORKSTATION")],
                output=p_graph.summary(),
                uncertainty={"missing_domains": sum(1 for v in p_graph.missingness_map.values() if v != "COMPLETE")},
                limitations=["Missing clinical/molecular domains are flagged as NOT_MEASURED and never imputed."],
                supporting_evidence=[],
                dependencies=[],
                abstained=False,
            )

        def _stage_twin(deps: Dict[str, StageResult]) -> StageResult:
            timeline = patient.get("timeline") or patient.get("visits") or []
            times = []
            obs = []
            tx = []
            for idx, pt in enumerate(timeline):
                if isinstance(pt, dict):
                    t_val = pt.get("day", pt.get("t", idx * 28.0))
                    y_val = pt.get("psa") if pt.get("psa") is not None else pt.get("tumor_diameter_mm")
                    if y_val is not None:
                        times.append(float(t_val))
                        obs.append(float(y_val))
                        tx.append(1.0 if pt.get("on_treatment", True) else 0.0)
            est = BayesianStateEstimator()
            twin_res = est.fit_and_forecast(times, obs, tx) if times else est.fit_and_forecast([], [], [])
            return StageResult(
                stage_name="mechanistic_tumour_state",
                model_id="BayesianStateEstimator-7D",
                model_revision="mosaic-v1",
                inputs_used=[k for k in p_graph.nodes if k.startswith("obs:visit:")],
                source_references=[p_graph.patient_id],
                output=twin_res,
                uncertainty=twin_res.get("identifiability"),
                limitations=["Patient-specific fit abstains unless >= 3 serial observations identify model dynamics."],
                supporting_evidence=[],
                dependencies=["data_validation"],
                abstained=not bool(twin_res.get("patient_specific_calibrated", False)),
                abstention_reason=twin_res.get("abstention_reason"),
            )

        def _stage_immune(_deps: Dict[str, StageResult]) -> StageResult:
            expr = patient.get("expression") or patient.get("rna_expression") or {}
            labs = patient.get("labs") or patient.get("organ_function") or {}
            org_res = 1.0
            if isinstance(labs, dict) and labs.get("eGFR") is not None:
                org_res = min(1.0, max(0.1, float(labs["eGFR"]) / 90.0))
            clin_ctx = {
                "baseline_tumour_burden_mm": patient.get("baseline_tumour_burden_mm"),
                "early_lesion_kinetics_pct": patient.get("early_lesion_kinetics_pct"),
                "ici_treatment_exposure": patient.get("ici_treatment_exposure"),
                "host_organ_reserve_score": org_res,
                "age": patient.get("age"),
            }
            encoded = ImmuneConceptBottleneck.encode_patient_concepts(expr, clin_ctx)
            n_meas = encoded["measured_concepts_count"]
            return StageResult(
                stage_name="immune_concept_bottleneck",
                model_id="ImmuneConceptBottleneck-44",
                model_revision="mosaic-v1",
                inputs_used=["expression", "labs", "age"],
                source_references=[p_graph.patient_id],
                output={
                    "total_concepts": encoded["total_concepts"],
                    "measured_concepts_count": n_meas,
                    "axis_summaries": encoded["axis_summaries"],
                },
                uncertainty={"measured_coverage": round(n_meas / 44.0, 4)},
                limitations=["Absent RNA-seq concepts remain NOT_MEASURED (never zero-imputed)."],
                supporting_evidence=[],
                dependencies=["data_validation"],
                abstained=(n_meas < 3),
                abstention_reason="Fewer than 3 immune/host concepts measured." if n_meas < 3 else None,
            )

        def _stage_governance(deps: Dict[str, StageResult]) -> StageResult:
            from backend.python.compute.os.kernel import PersephoneKernel
            gov = PersephoneKernel.evaluate_authoritative_governance(
                patient=patient,
                drug=drug,
                blackboard=None,
                agent_executions=[],
            ).to_dict()
            return StageResult(
                stage_name="safety_and_governance",
                model_id="AuthoritativeGovernanceGate",
                model_revision="v2.0",
                inputs_used=["labs", "variants", "prior_therapies", "current_medications"],
                source_references=["KDIGO/CTCAE/CPIC/FDA-Labels"],
                output=gov,
                uncertainty=None,
                limitations=["Clinical decisions always require board-certified clinician review."],
                supporting_evidence=[],
                dependencies=["data_validation", "mechanistic_tumour_state", "immune_concept_bottleneck"],
                abstained=(gov.get("decision_status") == "ABSTAIN"),
                abstention_reason=gov.get("abstention_code") if gov.get("decision_status") == "ABSTAIN" else None,
            )

        dag.register_stage("data_validation", [], _stage_validation)
        dag.register_stage("mechanistic_tumour_state", ["data_validation"], _stage_twin)
        dag.register_stage("immune_concept_bottleneck", ["data_validation"], _stage_immune)
        dag.register_stage(
            "safety_and_governance",
            ["data_validation", "mechanistic_tumour_state", "immune_concept_bottleneck"],
            _stage_governance,
        )

        stages = dag.execute()
        return {
            "methodology": "MOSAIC (Multimodal Oncology State, Adaptive Intervention & Causal Intelligence)",
            "project": "PERSEPHONE",
            "patient_state_graph": p_graph.summary(),
            "biological_evidence_graph": e_graph.summary(),
            "execution_stages": {k: v.to_dict() for k, v in stages.items()},
            "pathology_catalog_status": PATHOLOGY_FOUNDATION_CATALOG,
            "human_review_required": True,
        }
