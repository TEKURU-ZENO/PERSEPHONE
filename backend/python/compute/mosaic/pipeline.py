"""
MOSAIC End-to-End Orchestrator (`MosaicOrchestrator`) integrating:
1. `PatientStateGraph` (strictly observed patient measurements & explicit missingness)
2. `BiologicalEvidenceGraph` (external biological & clinical knowledge, strictly separate from observed patient state)
3. `MosaicExecutionDAG` running non-voting typed specialists with explicit missingness & dependencies:
   - `data_validation`: `RecordOriginContract` + `summarize_explicit_missingness`
   - `genomics_analysis`: Somatic alteration / HRD / TMB / MSI structured evaluation
   - `mechanistic_tumour_state`: `BayesianStateEstimator-7D` (requires real timestamps + known treatment exposure)
   - `immune_concept_bottleneck`: `ImmuneConceptBottleneck-44` (explicit `None` on unmeasured genes & organ reserve)
   - `pathology_inference`: Diagnostic pathology image/WSS morphology gate (abstains cleanly if slides absent)
   - `cellular_response`: `EXPERIMENTAL_CANCER_MODEL` (`AdaptiveCellularResponseRouter` / perturbation hypothesis; strictly `clinical_translation_allowed=False`)
   - `clinical_trial_retrieval`: `HierarchicalDocumentRetriever` protocol/criterion retrieval
   - `safety_and_governance`: Post-pipeline `PersephoneKernel.evaluate_authoritative_governance` fed actual executed DAG stage summaries (`human_review_required=True`).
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
    """Runs the complete MOSAIC three-graph multimodal pipeline on one patient record."""

    @classmethod
    def run(
        cls,
        patient: Dict[str, Any],
        *,
        strict_scientific_mode: bool = True,
        execution_mode: str = "scientific",
        drug: Optional[str] = None,
        protocols: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        mode_l = str(execution_mode or ("scientific" if strict_scientific_mode else "workstation")).strip().lower()
        enforce_strict = bool(strict_scientific_mode) and (mode_l != "workstation")

        # 1. Patient State Graph (observed facts + missingness only; blocks unverified/synthetic in scientific mode)
        p_graph = PatientStateGraph.from_patient_record(
            patient, strict_scientific_mode=enforce_strict
        )

        # 2. Biological & Evidence Graph (external curated links with explicit source citations; never observed patient truth)
        e_graph = BiologicalEvidenceGraph()
        variants = patient.get("variants") or patient.get("somatic_mutations") or []
        source_ref = str(
            (patient.get("provenance") or {}).get("source_record_id")
            or p_graph.provenance_contract.get("source_record_id")
            or p_graph.patient_id
        )
        for v in variants:
            gene = str(v.get("gene") if isinstance(v, dict) else v).split()[0].upper()
            v_str = str(v.get("variant") if isinstance(v, dict) and v.get("variant") else v)
            if gene:
                e_graph.add_node(f"gene:{gene}", "GENE", gene)
                if drug:
                    e_graph.add_node(f"drug:{drug}", "DRUG", str(drug))
                    e_graph.add_edge(EvidenceEdge(
                        source_id=f"gene:{gene}",
                        relation="HYPOTHESIZED_BIOMARKER_FOR",
                        target_id=f"drug:{drug}",
                        evidence_level="UNVERIFIED_HYPOTHESIS",
                        source_citation=f"SourceRecord:{source_ref}|Variant:{v_str}|Relation:HYPOTHESIZED_BIOMARKER_FOR",
                    ))

        # 3. Multimodal Execution DAG
        dag = MosaicExecutionDAG()

        def _stage_validation(_deps: Dict[str, StageResult]) -> StageResult:
            return StageResult(
                stage_name="data_validation",
                model_id="RecordOriginContract+ExplicitMissingness",
                model_revision="PERSEPHONE-strict" if enforce_strict else "workstation",
                inputs_used=sorted(p_graph.nodes.keys()),
                source_references=[p_graph.provenance_contract.get("source_dataset", "UNVERIFIED_WORKSTATION")],
                output={
                    **p_graph.summary(),
                    "execution_mode": "scientific" if enforce_strict else "exploratory_workstation",
                    "valid_for_scientific_pipeline": p_graph.provenance_contract.get("validation_status") != "CLINICIAN_ENTERED_UNVERIFIED",
                },
                uncertainty={"missing_domains": sum(1 for v in p_graph.missingness_map.values() if v != "COMPLETE")},
                limitations=["Missing clinical/molecular domains are flagged as NOT_MEASURED and never imputed."],
                supporting_evidence=[],
                dependencies=[],
                abstained=False,
            )

        def _stage_genomics(_deps: Dict[str, StageResult]) -> StageResult:
            raw_vars = patient.get("variants") or patient.get("somatic_mutations") or []
            if not raw_vars:
                return StageResult(
                    stage_name="genomics_analysis",
                    model_id="GenomicVariantClassifier",
                    model_revision="v2.0",
                    inputs_used=[],
                    source_references=[p_graph.patient_id],
                    output={"variant_count": 0, "biomarkers": {"hrd": patient.get("hrd_score"), "tmb": patient.get("tmb"), "msi": patient.get("msi_status")}},
                    uncertainty={"reason": "No somatic/germline variants provided."},
                    limitations=["Genomic interpretation abstained when variant calls are absent."],
                    supporting_evidence=[],
                    dependencies=["data_validation"],
                    abstained=True,
                    abstention_reason="ABSTAINED_NO_GENOMIC_VARIANTS",
                )
            genes_hit = [str(v.get("gene") if isinstance(v, dict) else v).split()[0].upper() for v in raw_vars]
            return StageResult(
                stage_name="genomics_analysis",
                model_id="GenomicVariantClassifier",
                model_revision="v2.0",
                inputs_used=["variants", "hrd_score", "tmb", "msi_status"],
                source_references=[f"PatientRecord:{source_ref}"],
                output={
                    "variant_count": len(raw_vars),
                    "genes": sorted(set(genes_hit)),
                    "hrd_score": patient.get("hrd_score"),
                    "tmb": patient.get("tmb"),
                    "msi_status": patient.get("msi_status"),
                },
                uncertainty=None,
                limitations=["Variant pathogenicity and fusion status remain subject to downstream Clinical Safety Gate."],
                supporting_evidence=[],
                dependencies=["data_validation"],
                abstained=False,
            )

        def _stage_twin(_deps: Dict[str, StageResult]) -> StageResult:
            timeline = patient.get("timeline") or patient.get("visits") or []
            times: List[float] = []
            obs: List[float] = []
            tx: List[float] = []
            for pt in timeline:
                if not isinstance(pt, dict):
                    continue
                t_val = pt.get("day") if pt.get("day") is not None else (
                    pt.get("elapsed_days") if pt.get("elapsed_days") is not None else pt.get("t")
                )
                tx_raw = pt.get("on_treatment") if pt.get("on_treatment") is not None else pt.get("treatment")
                y_val = pt.get("psa") if pt.get("psa") is not None else pt.get("tumor_diameter_mm")
                # Require REAL timestamps AND REAL treatment status; never fabricate idx*28 or default tx=1.0
                if t_val is None:
                    return StageResult(
                        stage_name="mechanistic_tumour_state",
                        model_id="BayesianStateEstimator-7D",
                        model_revision="mosaic-v2",
                        inputs_used=[],
                        source_references=[p_graph.patient_id],
                        output={"status": "ABSTAINED_MISSING_TIMESTAMPS", "patient_specific_calibrated": False},
                        uncertainty=None,
                        limitations=["Longitudinal visit missing explicit timestamp; refused synthetic spacing."],
                        supporting_evidence=[],
                        dependencies=["data_validation"],
                        abstained=True,
                        abstention_reason="ABSTAINED_MISSING_TIMESTAMPS",
                    )
                if tx_raw is None:
                    return StageResult(
                        stage_name="mechanistic_tumour_state",
                        model_id="BayesianStateEstimator-7D",
                        model_revision="mosaic-v2",
                        inputs_used=[],
                        source_references=[p_graph.patient_id],
                        output={"status": "ABSTAINED_UNKNOWN_TREATMENT_EXPOSURE", "patient_specific_calibrated": False},
                        uncertainty=None,
                        limitations=["Longitudinal visit missing treatment exposure flag; refused default on_treatment=1.0."],
                        supporting_evidence=[],
                        dependencies=["data_validation"],
                        abstained=True,
                        abstention_reason="ABSTAINED_UNKNOWN_TREATMENT_EXPOSURE",
                    )
                if y_val is not None:
                    times.append(float(t_val))
                    obs.append(float(y_val))
                    tx.append(1.0 if bool(tx_raw) else 0.0)
            est = BayesianStateEstimator()
            twin_res = est.fit_and_forecast(times, obs, tx) if times else est.fit_and_forecast([], [], [])
            return StageResult(
                stage_name="mechanistic_tumour_state",
                model_id="BayesianStateEstimator-7D",
                model_revision="mosaic-v2",
                inputs_used=[k for k in p_graph.nodes if k.startswith("obs:visit:")],
                source_references=[p_graph.patient_id],
                output=twin_res,
                uncertainty=twin_res.get("identifiability"),
                limitations=["Fits 4 kinetic parameters to 1 scalar series; abstains unless >=3 visits pass Fisher identifiability."],
                supporting_evidence=[],
                dependencies=["data_validation"],
                abstained=not bool(twin_res.get("patient_specific_calibrated", False)),
                abstention_reason=twin_res.get("abstention_reason"),
            )

        def _stage_immune(_deps: Dict[str, StageResult]) -> StageResult:
            expr = patient.get("expression") or patient.get("rna_expression") or {}
            # Never fabricate host_organ_reserve_score=1.0 when organ reserve or labs are absent
            org_res = patient.get("host_organ_reserve_score")
            clin_ctx = {
                "baseline_tumour_burden_mm": patient.get("baseline_tumour_burden_mm"),
                "early_lesion_kinetics_pct": patient.get("early_lesion_kinetics_pct"),
                "ici_treatment_exposure": patient.get("ici_treatment_exposure"),
                "host_organ_reserve_score": float(org_res) if org_res is not None else None,
                "stage": patient.get("stage"),
                "age": patient.get("age"),
            }
            encoded = ImmuneConceptBottleneck.encode_patient_concepts(expr, clin_ctx)
            n_meas = encoded["measured_concepts_count"]
            return StageResult(
                stage_name="immune_concept_bottleneck",
                model_id="ImmuneConceptBottleneck-44",
                model_revision="mosaic-v2",
                inputs_used=["expression", "age", "stage"],
                source_references=[p_graph.patient_id],
                output={
                    "total_concepts": encoded["total_concepts"],
                    "measured_concepts_count": n_meas,
                    "axis_summaries": encoded["axis_summaries"],
                    "clinical_covariates_separate": encoded["clinical_covariates_separate"],
                },
                uncertainty={"measured_coverage": round(n_meas / 44.0, 4)},
                limitations=["Absent RNA-seq concepts and unmeasured host organ reserve remain NOT_MEASURED."],
                supporting_evidence=[],
                dependencies=["data_validation"],
                abstained=(n_meas < 3),
                abstention_reason="Fewer than 3 immune/host concepts measured." if n_meas < 3 else None,
            )

        def _stage_pathology(_deps: Dict[str, StageResult]) -> StageResult:
            path_data = patient.get("pathology") or patient.get("wsi_slides")
            if not path_data:
                return StageResult(
                    stage_name="pathology_inference",
                    model_id="PERSEPHONE-Pathology",
                    model_revision="BM-11-v2",
                    inputs_used=[],
                    source_references=[],
                    output={"status": "ABSTAINED_NO_PATHOLOGY_MEASUREMENTS", "catalog_reference": PATHOLOGY_FOUNDATION_CATALOG},
                    uncertainty=None,
                    limitations=["Pathology catalog metadata is not clinical pathology inference; slides/ROIs not supplied."],
                    supporting_evidence=[],
                    dependencies=["data_validation"],
                    abstained=True,
                    abstention_reason="ABSTAINED_NO_PATHOLOGY_MEASUREMENTS",
                )
            return StageResult(
                stage_name="pathology_inference",
                model_id="PERSEPHONE-Pathology",
                model_revision="BM-11-v2",
                inputs_used=["pathology"],
                source_references=[f"PatientRecord:{source_ref}"],
                output={"status": "PATHOLOGY_EVIDENCE_RECEIVED", "pathology": path_data},
                uncertainty=None,
                limitations=["Dense hospital pixel segmentation retains DenseNet121 baseline; histology requires pathologist sign-off."],
                supporting_evidence=[],
                dependencies=["data_validation"],
                abstained=False,
            )

        def _stage_cellular(_deps: Dict[str, StageResult]) -> StageResult:
            return StageResult(
                stage_name="cellular_response",
                model_id="Zo1SingleCellOperator+AdaptiveRouter",
                model_revision="Tahoe100M-v2",
                inputs_used=["drug"] if drug else [],
                source_references=["Tahoe-100M (EXPERIMENTAL_CANCER_MODEL)"],
                output={
                    "status": "EXPERIMENTAL_HYPOTHESIS_ONLY" if drug else "ABSTAINED_NO_PERTURBATION_DRUG",
                    "drug_queried": drug,
                    "epistemic_class": "EXPERIMENTAL_CANCER_MODEL",
                    "clinical_translation_allowed": False,
                },
                uncertainty={"in_vitro_preclinical_only": True},
                limitations=["Single-cell perturbation comparator is strictly EXPERIMENTAL_CANCER_MODEL and quarantined from patient treatment predictions."],
                supporting_evidence=[],
                dependencies=["genomics_analysis"],
                abstained=(not bool(drug)),
                abstention_reason="ABSTAINED_NO_PERTURBATION_DRUG" if not drug else None,
            )

        def _stage_trials(_deps: Dict[str, StageResult]) -> StageResult:
            from backend.python.compute.mosaic.hierarchical_retriever import HierarchicalDocumentRetriever
            if not protocols:
                return StageResult(
                    stage_name="clinical_trial_retrieval",
                    model_id="HierarchicalDocumentRetriever-STAIR",
                    model_revision="BM-13-v2",
                    inputs_used=[],
                    source_references=[],
                    output={"status": "ABSTAINED_NO_TRIAL_CORPUS_SUPPLIED", "hits": []},
                    uncertainty=None,
                    limitations=["No verified ClinicalTrials.gov protocol corpus supplied to orchestrator call."],
                    supporting_evidence=[],
                    dependencies=["genomics_analysis"],
                    abstained=True,
                    abstention_reason="ABSTAINED_NO_TRIAL_CORPUS_SUPPLIED",
                )
            retriever = HierarchicalDocumentRetriever.from_protocols(protocols)
            q_txt = " ".join([str(patient.get("cancer_type") or ""), str(drug or "")]).strip()
            hits = retriever.query(q_txt, top_k=5) if q_txt else []
            return StageResult(
                stage_name="clinical_trial_retrieval",
                model_id="HierarchicalDocumentRetriever-STAIR",
                model_revision="BM-13-v2",
                inputs_used=["cancer_type", "variants", "drug"],
                source_references=[h.get("nct_id", "") for h in hits if isinstance(h, dict)],
                output={"status": "RETRIEVED_PROTOCOL_SECTIONS", "hits": hits},
                uncertainty=None,
                limitations=["Retrieval candidates require criterion-level EligibilitySafetyGate and clinician verification."],
                supporting_evidence=[],
                dependencies=["genomics_analysis"],
                abstained=(len(hits) == 0),
                abstention_reason="NO_MATCHING_PROTOCOL_SECTIONS" if not hits else None,
            )

        def _stage_governance(deps: Dict[str, StageResult]) -> StageResult:
            from backend.python.compute.os.kernel import COMPLETED, NO_DATA, PersephoneKernel
            exec_records = [
                {
                    "agent": sname,
                    "status": NO_DATA if sres.abstained else COMPLETED,
                    "abstained": sres.abstained,
                    "abstention_reason": sres.abstention_reason,
                    "model_id": sres.model_id,
                }
                for sname, sres in deps.items()
            ]
            gov = PersephoneKernel.evaluate_authoritative_governance(
                patient=patient,
                drug=drug,
                blackboard=None,
                agent_executions=exec_records,
            ).to_dict()
            return StageResult(
                stage_name="safety_and_governance",
                model_id="AuthoritativeGovernanceGate",
                model_revision="PERSEPHONE-governance",
                inputs_used=["labs", "variants", "prior_therapies", "current_medications", "upstream_stage_executions"],
                source_references=["KDIGO/CTCAE/CPIC/FDA-Labels"],
                output={**gov, "recorded_specialist_executions": len(exec_records)},
                uncertainty=None,
                limitations=["Clinical decisions always require board-certified clinician review."],
                supporting_evidence=[],
                dependencies=[
                    "data_validation",
                    "genomics_analysis",
                    "mechanistic_tumour_state",
                    "immune_concept_bottleneck",
                    "pathology_inference",
                    "cellular_response",
                    "clinical_trial_retrieval",
                ],
                abstained=(gov.get("decision_status") == "ABSTAIN"),
                abstention_reason=gov.get("abstention_code") if gov.get("decision_status") == "ABSTAIN" else None,
            )

        dag.register_stage("data_validation", [], _stage_validation)
        dag.register_stage("genomics_analysis", ["data_validation"], _stage_genomics)
        dag.register_stage("mechanistic_tumour_state", ["data_validation"], _stage_twin)
        dag.register_stage("immune_concept_bottleneck", ["data_validation"], _stage_immune)
        dag.register_stage("pathology_inference", ["data_validation"], _stage_pathology)
        dag.register_stage("cellular_response", ["genomics_analysis"], _stage_cellular)
        dag.register_stage("clinical_trial_retrieval", ["genomics_analysis"], _stage_trials)
        dag.register_stage(
            "safety_and_governance",
            [
                "data_validation",
                "genomics_analysis",
                "mechanistic_tumour_state",
                "immune_concept_bottleneck",
                "pathology_inference",
                "cellular_response",
                "clinical_trial_retrieval",
            ],
            _stage_governance,
        )

        stages = dag.execute()
        return {
            "methodology": "MOSAIC (Multimodal Oncology State, Adaptive Intervention & Causal Intelligence)",
            "project": "PERSEPHONE",
            "execution_mode": "scientific" if enforce_strict else "exploratory_workstation",
            "patient_state_graph": p_graph.summary(),
            "biological_evidence_graph": e_graph.summary(),
            "execution_stages": {k: v.to_dict() for k, v in stages.items()},
            "pathology_catalog_status": PATHOLOGY_FOUNDATION_CATALOG,
            "human_review_required": True,
        }
