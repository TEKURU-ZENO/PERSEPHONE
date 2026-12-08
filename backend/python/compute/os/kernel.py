"""
PERSEPHONE OS Kernel v2.0.

Authoritative execution backbone across all 5 Intelligence Planes:
1. Single Canonical `ClinicalCaseContext` & `RunScopedBlackboard` (zero split state)
2. Dynamic Dependency-Aware Concurrent `DAGScheduler`
3. Run-Isolated Event Stream, Observability, and Merkle Provenance Ledger
4. Post-Pipeline Authoritative `GovernanceDecisionRecord` evaluating labs, missingness,
   organ safety, pharmacogenomics, drug interactions, resistance, unclear variant types,
   multimodal discordance, and critical agent failures
5. Final report strictly bound to `GovernanceDecisionRecord` (cannot override governance)
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Tuple

from backend.python.compute.ai_runtime.agents.runner import (
    COMPLETED,
    FAILED,
    NO_DATA,
    NO_MODEL,
    prepare_patient,
)
from backend.python.compute.ai_runtime.router.router import ModelRouter
from backend.python.compute.clinical_evidence.lab_units import require_valid_labs
from backend.python.compute.clinical_evidence.patient_input import raw_patient_variants, required_patient_fields
from backend.python.compute.common.provenance_contract import (
    ProvenanceViolationError,
    inspect_for_synthetic_contamination,
    summarize_explicit_missingness,
)
from backend.python.compute.governance.registry import GovernanceRegistry
from backend.python.compute.os.context import ClinicalCaseContext, PipelineState
from backend.python.compute.os.contracts.case import ExecutionRunMetadata
from backend.python.compute.os.contracts.governance import (
    AbstentionReasonCode,
    GovernanceDecisionRecord,
    GovernanceStatus,
)
from backend.python.compute.os.dag_scheduler import BLOCKED_MISSING_DEPENDENCY, DAGScheduler, NOT_RUN_MISSING_DATA
from backend.python.compute.os.event_bus import OSEventBus
from backend.python.compute.os.manifest import ExperimentManifestEngine
from backend.python.compute.os.observability import OSObservabilityMonitor
from backend.python.compute.os.planes import PlaneRegistry
from backend.python.compute.os.provenance import ProvenanceLedger
from backend.python.compute.os.run_state import (
    RunScopedBlackboard,
    RunScopedEventBus,
    RunScopedObservability,
    RunScopedProvenanceLedger,
)

logger = logging.getLogger("PERSEPHONE_Kernel")

REQUIRED_LABS = ("eGFR", "AST_ALT_xULN", "ANC", "platelets", "QTc")


class PersephoneKernel:
    """
    PERSEPHONE OS Kernel v2.0.
    Executes clinical cases across the 5 Planes through one canonical ClinicalCaseContext,
    dependency-aware DAG waves, run-isolated provenance, and final authoritative governance.
    """

    def __init__(self, max_dag_workers: int = 4):
        self.event_bus = OSEventBus()
        self.provenance_ledger = ProvenanceLedger()
        self.observability = OSObservabilityMonitor()
        self.scheduler = DAGScheduler(max_workers=max_dag_workers)

    @staticmethod
    def evaluate_authoritative_governance(
        patient: Dict[str, Any],
        drug: Optional[str] = None,
        blackboard: Optional[RunScopedBlackboard] = None,
        agent_executions: Optional[List[Dict[str, Any]]] = None,
        provenance_refs: Optional[List[str]] = None,
    ) -> GovernanceDecisionRecord:
        """
        Computes the authoritative post-pipeline GovernanceDecisionRecord after upstream
        planes complete, synthesizing lab safety, KDIGO/CTCAE/CPIC rules, drug interactions,
        resistance/variant checks, missingness, multimodal discordance, and agent failures.
        """
        labs = require_valid_labs(patient.get("labs") or patient.get("organ_function") or patient.get("organFunction"))
        missing_labs = [lab for lab in REQUIRED_LABS if labs.get(lab) is None]
        cancer_type = patient.get("cancer_type") or patient.get("diagnosis") or patient.get("cancerType")
        stage = patient.get("stage")

        egfr = labs.get("eGFR")
        ast_alt = labs.get("AST_ALT_xULN")
        anc = labs.get("ANC")
        platelets = labs.get("platelets")
        qtc = labs.get("QTc")

        def beyond(value: Any, limit: float, above: bool = True) -> bool:
            return value is not None and (float(value) > limit if above else float(value) < limit)

        blocking_findings: List[Dict[str, Any]] = []
        warnings: List[Dict[str, Any]] = []
        reasons: List[str] = []
        required_actions: List[str] = ["Review renal function, hepatic labs, and CTCAE parameters prior to cycle initiation."]

        # 1. Diagnosis presence check
        if not cancer_type:
            blocking_findings.append({"category": "missing_diagnosis", "detail": "Primary cancer diagnosis is missing."})
            reasons.append("Authoritative governance abstained: primary cancer diagnosis is missing.")

        # 2. Severe organ toxicity check
        severe = []
        if beyond(egfr, 30.0, above=False):
            severe.append(f"eGFR={egfr} mL/min (<30)")
        if beyond(ast_alt, 5.0):
            severe.append(f"AST/ALT={ast_alt}x ULN (>5x)")
        if beyond(anc, 1000.0, above=False):
            severe.append(f"ANC={anc} (<1000)")
        if beyond(platelets, 50000.0, above=False):
            severe.append(f"platelets={platelets} (<50000)")
        if beyond(qtc, 480.0):
            severe.append(f"QTc={qtc} ms (>480)")

        if severe:
            blocking_findings.append({"category": "severe_organ_impairment", "detail": "; ".join(severe)})
            reasons.append("Severe clinical contraindication: " + "; ".join(severe) + ".")

        # 3. Missing mandatory safety labs check
        if missing_labs:
            blocking_findings.append({"category": "missing_labs", "missing": list(missing_labs)})
            reasons.append("Safety could not be assessed. Missing labs: " + ", ".join(missing_labs) + ".")

        # 4. Drug-specific KDIGO / CTCAE / CPIC / contraindication check
        explicit_drug = drug or patient.get("proposedDrug") or patient.get("recommendedTherapy")
        resolved_drug = explicit_drug
        if not resolved_drug and blackboard is not None:
            top_drugs = blackboard.read("DRUG_SENSITIVITY_SCORES") or []
            if top_drugs and isinstance(top_drugs[0], dict):
                resolved_drug = top_drugs[0].get("drug")

        if resolved_drug:
            safety_eval = GovernanceRegistry.evaluate_safety(patient, resolved_drug)
            c_rules = safety_eval.get("clinical_rules", {})
            contra = safety_eval.get("contraindications", {})
            for v in c_rules.get("violations", []):
                msg = v.get("message") or str(v) if isinstance(v, dict) else str(v)
                blocking_findings.append({"category": "clinical_safety_rule", "drug": resolved_drug, "detail": msg})
                if msg not in reasons:
                    reasons.append(f"Safety rule violation for {resolved_drug}: {msg}")
            for c in contra.get("contraindications", []):
                msg = c.get("reason") or c.get("message") or str(c) if isinstance(c, dict) else str(c)
                blocking_findings.append({"category": "pharmacogenomic_or_allergy_contraindication", "drug": resolved_drug, "detail": msg})
                if msg not in reasons:
                    reasons.append(f"Contraindication for {resolved_drug}: {msg}")
            for cau in c_rules.get("cautions", []):
                msg = cau.get("message") or str(cau) if isinstance(cau, dict) else str(cau)
                warnings.append({"category": "organ_dose_caution", "drug": resolved_drug, "detail": msg})

        if resolved_drug:
            from backend.python.compute.clinical_evidence.safety_gate import DeterministicSafetyGate
            from backend.python.compute.clinical_evidence.schemas import EvidenceRecommendation, PatientClinicalProfile
            from backend.python.compute.trials.eligibility_extractor import EligibilityExtractor

            def _norm_mut_entry(item: Any) -> str:
                if isinstance(item, dict):
                    g = str(item.get("gene") or "").strip().upper()
                    alt = EligibilityExtractor.normalize_protein_change(
                        item.get("alteration") or item.get("variant") or item.get("effect") or ""
                    )
                    return f"{g} {alt}".strip() if g else str(alt)
                raw_s = str(item).strip()
                parts = raw_s.split()
                if len(parts) == 2 and parts[1].startswith("p."):
                    return f"{parts[0].upper()} {EligibilityExtractor.normalize_protein_change(parts[1])}"
                return raw_s

            somatic_muts = list(patient.get("somatic_mutations") or patient.get("variants") or (patient.get("genomics") or {}).get("variants") or [])
            germline_muts = list(patient.get("germline_variants") or [])
            prof = PatientClinicalProfile(
                patient_id=str(patient.get("id") or "os-case"),
                cancer_type=str(cancer_type or ""),
                stage=str(stage or ""),
                somatic_mutations=[_norm_mut_entry(m) for m in somatic_muts],
                germline_variants=[_norm_mut_entry(g) for g in germline_muts],
                prior_therapies=[str(t) for t in (patient.get("prior_therapies") or [])],
                allergies_hypersensitivities=[str(a) for a in (patient.get("allergies_hypersensitivities") or patient.get("allergies") or [])],
                organ_function=labs,
                current_medications=[str(m) for m in (patient.get("current_medications") or [])],
            )
            gate_check = DeterministicSafetyGate.evaluate(prof, EvidenceRecommendation(recommendation=str(resolved_drug)), offer_alternative=False)
            if not gate_check.passed:
                for viol in gate_check.violations:
                    blocking_findings.append({"category": "deterministic_safety_gate", "drug": resolved_drug, "detail": viol})
                    if viol not in reasons:
                        reasons.append(viol)
            elif gate_check.requires_override and gate_check.override_reason:
                warnings.append({"category": "deterministic_safety_override", "drug": resolved_drug, "detail": gate_check.override_reason})

        # 5. Evidence DAG safety gate, resistance, unclear variant type, and label interactions
        discordance_score = 0.0
        evidence_sufficiency = "SUFFICIENT"
        if blackboard is not None:
            ev_rec = blackboard.read("llm_evidence_recommendation")
            if isinstance(ev_rec, dict):
                if not ev_rec.get("safety_gate_passed", True) or ev_rec.get("abstained", False):
                    abstain_msg = ev_rec.get("abstention_reason") or "Evidence pipeline abstained or blocked candidate therapy."
                    blocking_findings.append({"category": "evidence_pipeline_gate", "detail": abstain_msg})
                    reasons.append(abstain_msg)
                    evidence_sufficiency = "INSUFFICIENT"
                elif ev_rec.get("requires_oncologist_signoff"):
                    warnings.append({
                        "category": "evidence_signoff_required",
                        "detail": "Evidence pipeline flagged label drug interaction or weak source entailment requiring oncologist sign-off.",
                    })
            gov_agent_dec = blackboard.read("GOVERNANCE_DECISION")
            if isinstance(gov_agent_dec, dict):
                discordance_score = float(gov_agent_dec.get("discordance_score") or 0.0)
                if discordance_score > 0.50:
                    blocking_findings.append({
                        "category": "multimodal_discordance",
                        "detail": f"Multimodal discordance score {discordance_score:.2f} exceeds 0.50 threshold.",
                    })
                    reasons.append(f"Multimodal signal discordance ({discordance_score:.2f}) exceeds safety threshold.")

        # 6. Critical upstream agent failure check (optional agent failures are strictly contained!)
        execs = agent_executions or []
        evaluated_agents = [a.get("id", "") for a in execs if a.get("status") == COMPLETED]
        critical_failures = [
            a for a in execs
            if a.get("critical", True) and a.get("status") in (FAILED, BLOCKED_MISSING_DEPENDENCY)
        ]
        optional_failures = [
            a for a in execs
            if not a.get("critical", True) and a.get("status") in (FAILED, BLOCKED_MISSING_DEPENDENCY)
        ]
        for cf in critical_failures:
            blocking_findings.append({
                "category": "critical_agent_failure",
                "agent_id": cf.get("id"),
                "detail": cf.get("error") or "Critical agent failed.",
            })
            reasons.append(f"Critical plane agent '{cf.get('id')}' failed: {cf.get('error')}")
        for of in optional_failures:
            warnings.append({
                "category": "contained_optional_agent_failure",
                "agent_id": of.get("id"),
                "detail": f"Optional agent '{of.get('id')}' failed and was contained without altering clinical decision.",
            })

        # 7. Moderate organ impairment and missing stage cautions
        if beyond(egfr, 50.0, above=False) or beyond(ast_alt, 3.0) or beyond(qtc, 450.0):
            warnings.append({
                "category": "moderate_organ_impairment",
                "detail": "Moderate organ impairment requires dose reduction and telemetry monitoring.",
            })
        if cancer_type and not stage:
            warnings.append({
                "category": "missing_stage",
                "detail": "Clinical stage was not supplied; stage-specific regimen eligibility requires clinician confirmation.",
            })

        # 8. Determine authoritative GovernanceStatus & AbstentionReasonCode
        has_safety_block = any(
            b["category"] in ("severe_organ_impairment", "clinical_safety_rule", "pharmacogenomic_or_allergy_contraindication", "deterministic_safety_gate")
            for b in blocking_findings
        )
        has_discordance_block = any(b["category"] == "multimodal_discordance" for b in blocking_findings)
        has_critical_failure = any(b["category"] == "critical_agent_failure" for b in blocking_findings)
        has_missing_or_evidence_block = any(
            b["category"] in ("missing_diagnosis", "missing_labs", "evidence_pipeline_gate")
            for b in blocking_findings
        )

        if has_safety_block:
            gov_status = GovernanceStatus.ABSTAIN
            abstain_code = AbstentionReasonCode.SAFETY_CONTRAINDICATION
        elif has_discordance_block:
            gov_status = GovernanceStatus.ABSTAIN
            abstain_code = AbstentionReasonCode.MULTIMODAL_DISCORDANCE
        elif has_critical_failure:
            gov_status = GovernanceStatus.ABSTAIN
            abstain_code = AbstentionReasonCode.GOVERNANCE_POLICY
        elif has_missing_or_evidence_block:
            gov_status = GovernanceStatus.ABSTAIN
            abstain_code = AbstentionReasonCode.INSUFFICIENT_EVIDENCE
            evidence_sufficiency = "INSUFFICIENT"
        elif warnings:
            gov_status = GovernanceStatus.CAUTION
            abstain_code = None
            for w in warnings:
                if w["detail"] not in reasons:
                    reasons.append(w["detail"])
            required_actions.append("Address caution findings and confirm dosing adjustments before therapy.")
        else:
            gov_status = GovernanceStatus.SUPPORTED
            abstain_code = None
            reasons.append("Supplied labs, organ clearances, and evaluated pipeline constraints passed deterministic safety checks.")

        return GovernanceDecisionRecord(
            status=gov_status,
            abstention_code=abstain_code,
            calibrated_confidence=None,
            reasons=reasons,
            blocking_findings=blocking_findings,
            warnings=warnings,
            evidence_sufficiency=evidence_sufficiency,
            safety_assessment={
                "labs": labs,
                "drug_evaluated": resolved_drug,
                "cleared": not has_safety_block and not missing_labs,
                "not_assessed": missing_labs,
            },
            discordance_score=discordance_score,
            provenance_refs=list(provenance_refs or []),
            evaluated_agents=evaluated_agents,
            required_actions=required_actions,
            clinician_review_required=True,
        )

    def execute_case(
        self,
        case_data: Dict[str, Any],
        case_id: Optional[str] = None,
        seed: int = 42,
        drug: Optional[str] = None,
        *,
        strict_scientific_mode: Optional[bool] = None,
        execution_mode: str = "workstation",
    ) -> ClinicalCaseContext:
        """
        Executes a complete clinical case through ONE canonical ClinicalCaseContext,
        the dependency-aware DAGScheduler, run-isolated state, and post-pipeline
        authoritative governance evaluation.
        """
        cid = case_id or case_data.get("id")
        if cid in (None, ""):
            raise ValueError("A case needs a patient id.")
        cid = str(cid)

        # Refuse implausible lab units immediately before any plane runs
        labs = require_valid_labs(case_data.get("labs") or case_data.get("organ_function") or case_data.get("organFunction"))
        mode_l = str(execution_mode or case_data.get("execution_mode") or "workstation").strip().lower()
        enforce_strict = (
            bool(strict_scientific_mode)
            if strict_scientific_mode is not None
            else (mode_l in ("scientific", "research", "benchmark", "training"))
        )
        provenance_audit = inspect_for_synthetic_contamination(case_data, strict_scientific_mode=enforce_strict)
        if provenance_audit.get("is_legacy_or_synthetic_fixture") or (
            enforce_strict and not provenance_audit.get("valid_for_scientific_pipeline", False)
        ):
            raise ProvenanceViolationError(
                f"Prohibited synthetic/demo/unverified record blocked from execution (markers={provenance_audit.get('synthetic_markers')})."
            )
        contract_with_scope = dict(provenance_audit["contract"])
        contract_with_scope["eligible_for_scientific_benchmark"] = (
            contract_with_scope.get("validation_status") != "CLINICIAN_ENTERED_UNVERIFIED"
        )
        missingness_map = summarize_explicit_missingness(case_data, required_labs=REQUIRED_LABS)

        run_meta = ExecutionRunMetadata(case_id=cid)
        run_id = run_meta.run_id
        context = ClinicalCaseContext(
            case_id=cid,
            run_id=run_id,
            patient_twin=case_data,
            inputs={"case": case_data, "drug": drug, "seed": seed, "execution_mode": mode_l},
            blackboard=RunScopedBlackboard(run_id),
            event_bus=RunScopedEventBus(run_id, global_bus=self.event_bus),
            provenance_ledger=RunScopedProvenanceLedger(run_id, global_ledger=self.provenance_ledger),
            observability=RunScopedObservability(run_id, global_monitor=self.observability),
            record_provenance=contract_with_scope,
            missingness_map=missingness_map,
            idempotency_key=run_meta.idempotency_key,
        )

        context.pipeline_state = PipelineState.INITIALIZING
        cancer_type = case_data.get("cancer_type") or case_data.get("diagnosis") or case_data.get("cancerType")
        prepared_twin = prepare_patient(case_data, str(cancer_type) if cancer_type else None)
        context.blackboard.write("patient_twin", prepared_twin, writer="kernel")

        context.event_bus.publish_event(
            event_type="CASE_INITIALIZED",
            plane="GOVERNANCE",
            agent_name="PersephoneKernel",
            payload={"case_id": cid, "run_id": run_id, "missingness_domains": sum(1 for v in missingness_map.values() if v != "COMPLETE")},
        )
        context.provenance_ledger.record_step(
            agent_id="patient_twin",
            plane="PATIENT",
            action="initialize_canonical_case_context",
            input_data={"case_id": cid, "source_file_hash": provenance_audit["contract"]["source_file_hash"]},
            output_data={"labs_supplied": sum(1 for k in REQUIRED_LABS if labs.get(k) is not None), "missingness": missingness_map},
            evidence_sources=[provenance_audit["contract"]["source_dataset"]],
        )

        # Resolve required patient fields for council execution
        context.pipeline_state = PipelineState.ANALYZING
        provider = ModelRouter.route_by_capability("json_mode")[1]
        missing_global_reason: Optional[str] = None
        req_fields: Optional[Dict[str, Any]] = None
        if not cancer_type:
            missing_global_reason = "The council did not run: Patient is missing required fields: cancer type (cancer_type, diagnosis or cancerType)."
        else:
            raw_vars = raw_patient_variants(case_data)
            if raw_vars is not None and case_data.get("stage"):
                try:
                    req_fields = required_patient_fields(case_data)
                except ValueError:
                    req_fields = None

        agent_execs = self.scheduler.execute_on_context(
            context=context,
            provider=provider,
            required_fields=req_fields,
            missing_global_reason=missing_global_reason,
        )
        context.agent_executions = agent_execs
        context.evidence_graph = context.blackboard.read("EVIDENCE_GRAPH") or {}
        context.simulation_state = context.blackboard.read("simulation_results") or {}

        # Post-pipeline authoritative Governance evaluation
        context.pipeline_state = PipelineState.GOVERNANCE_CHECK
        prov_leaf = context.provenance_ledger.merkle_leaf_hash
        gov_record = self.evaluate_authoritative_governance(
            patient=case_data,
            drug=drug,
            blackboard=context.blackboard,
            agent_executions=agent_execs,
            provenance_refs=[prov_leaf] if prov_leaf else [],
        )
        gov_dict = gov_record.to_dict()
        context.governance_state = gov_dict
        context.blackboard.write("GOVERNANCE_DECISION", gov_dict, writer="authoritative_governance")

        context.provenance_ledger.record_step(
            agent_id="governance",
            plane="GOVERNANCE",
            action="issue_authoritative_governance_decision",
            input_data={"labs": labs, "evaluated_agents": gov_record.evaluated_agents},
            output_data={"status": gov_record.status.value, "decision_hash": gov_record.decision_hash},
        )
        context.event_bus.publish_event(
            event_type="GOVERNANCE_DECISION_FINALIZED",
            plane="GOVERNANCE",
            agent_name="AuthoritativeGovernanceEngine",
            payload={"status": gov_record.status.value, "abstention_code": gov_dict["abstention_code"]},
        )

        # Build final report strictly bound to authoritative GovernanceDecisionRecord
        context.pipeline_state = PipelineState.REPORTING
        counts = {
            st: sum(1 for a in agent_execs if a["status"] == st)
            for st in (COMPLETED, NO_DATA, NO_MODEL, FAILED, BLOCKED_MISSING_DEPENDENCY, NOT_RUN_MISSING_DATA)
        }
        llm_report = context.blackboard.read("final_report")
        context.final_report = {
            "authoritative_governance_status": gov_record.status.value,
            "abstention_code": gov_dict["abstention_code"],
            "reasons": gov_record.reasons,
            "clinician_review_required": True,
            "llm_narrative": llm_report if isinstance(llm_report, dict) else None,
            "summary": (
                f"Authoritative governance verdict: {gov_record.status.value}. "
                f"Across {len(context.dag_waves)} DAG waves ({len(agent_execs)} council agents), "
                f"{counts[COMPLETED]} ran, {counts[NO_DATA]} had no data to work on, "
                f"{counts[NO_MODEL]} need a language model and did not run, "
                f"{counts[BLOCKED_MISSING_DEPENDENCY]} were blocked by missing dependencies, "
                f"and {counts[FAILED]} failed. No narrative or optional agent output can override governance."
            ),
        }

        context.provenance_trail = context.provenance_ledger.get_chain()
        context.pipeline_state = PipelineState.COMPLETED
        return context

    def run_council(self, patient: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """
        Executes council agents through the canonical DAGScheduler and returns `(executions, note)`.
        """
        context = self.execute_case(patient, case_id=str(patient.get("id") or "council-case"))
        provider = ModelRouter.route_by_capability("json_mode")[1]
        if all(a["status"] == NOT_RUN_MISSING_DATA for a in context.agent_executions):
            note = context.agent_executions[0]["error"] if context.agent_executions else "Missing patient data."
        elif not provider:
            note = "No language model is configured, so agents that need one did not run."
        else:
            note = None
        return context.agent_executions, note

    def run_case_pipeline(self, case_payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Executes a complete clinical case through the unified PersephoneKernel DAG runtime
        on one shared ClinicalCaseContext.
        """
        start_time = time.perf_counter()
        patient_data = case_payload.get("patient") or case_payload.get("case") or case_payload
        drug = case_payload.get("drug") or case_payload.get("proposed_drug")
        seed = int(case_payload.get("seed", 42))
        exec_mode = str(case_payload.get("execution_mode") or "workstation")

        context = self.execute_case(patient_data, seed=seed, drug=drug, execution_mode=exec_mode)
        agent_execs = context.agent_executions
        total_elapsed = round((time.perf_counter() - start_time) * 1000.0, 2)

        obs_summary = context.observability.finalize_run(total_elapsed, context.governance_state.get("status", "ABSTAIN"))
        plane_latencies = obs_summary["plane_latencies_ms"]

        counts = {
            status: sum(1 for a in agent_execs if a["status"] == status)
            for status in (COMPLETED, NO_DATA, NO_MODEL, FAILED, BLOCKED_MISSING_DEPENDENCY, NOT_RUN_MISSING_DATA)
        }
        provider = ModelRouter.route_by_capability("json_mode")[1]
        if counts[NOT_RUN_MISSING_DATA] == len(agent_execs) and agent_execs:
            council_note: Optional[str] = agent_execs[0]["error"]
        elif not provider:
            council_note = "No language model is configured, so agents that need one did not run."
        else:
            council_note = None

        manifest = ExperimentManifestEngine.generate_manifest(
            context=context,
            agent_executions=agent_execs,
            runtime_seed=seed,
        )
        provenance_check = context.provenance_ledger.verify_integrity()

        return {
            "case_id": context.case_id,
            "run_id": context.run_id,
            "status": "COMPLETED",
            "execution_status": context.execution_status.value,
            "pipeline_state": context.execution_status.value,
            "dag_waves": context.dag_waves,
            "record_provenance": context.record_provenance,
            "missingness_map": context.missingness_map,
            "governance": context.governance_state,
            "governance_decision": context.governance_state,
            "manifest": manifest,
            "manifest_id": manifest.get("experiment_id"),
            "provenance": provenance_check,
            "subscriber_errors": context.event_bus.get_subscriber_errors(),
            "agent_executions_count": counts[COMPLETED],
            "agents": agent_execs,
            "plane_latencies_ms": plane_latencies,
            "total_execution_time_ms": total_elapsed,
            "agent_status_counts": counts,
            "council_note": council_note,
            "final_report": context.final_report,
        }
