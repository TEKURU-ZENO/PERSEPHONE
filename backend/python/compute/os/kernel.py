"""
PERSEPHONE OS Kernel Module.
Central process, execution DAG scheduler, and lifecycle coordinator for PERSEPHONE OS.
Manages ClinicalCaseContext, PipelineState transitions, and 3-Tier Failure Containment.
"""
from typing import Dict, List, Any, Optional
import time
import logging
from backend.python.compute.os.context import ClinicalCaseContext, PipelineState
from backend.python.compute.os.contracts.case import CaseSchemaValidator, ExecutionRunMetadata
from backend.python.compute.os.contracts.governance import (
    GovernanceStatus,
    AbstentionReasonCode,
    GovernanceDecisionRecord
)
from backend.python.compute.os.planes import PlaneRegistry, PlaneType, AgentSpec
from backend.python.compute.os.event_bus import OSEventBus
from backend.python.compute.os.provenance import ProvenanceLedger
from backend.python.compute.os.observability import OSObservabilityMonitor
from backend.python.compute.os.manifest import ExperimentManifestEngine
from backend.python.compute.ai_runtime.agents.blackboard import BlackboardMemory
from backend.python.compute.ai_runtime.agents.runner import COMPLETED, FAILED, NO_DATA, NO_MODEL, prepare_patient, run_agents
from backend.python.compute.ai_runtime.router.router import ModelRouter
from backend.python.compute.clinical_evidence.lab_units import require_valid_labs
from backend.python.compute.clinical_evidence.patient_input import required_patient_fields

logger = logging.getLogger("PERSEPHONE_Kernel")


REQUIRED_LABS = ("eGFR", "AST_ALT_xULN", "ANC", "platelets", "QTc")


class PersephoneKernel:
    """
    PERSEPHONE OS Kernel v1.0.
    Executes clinical cases across the 5 Planes using a dependency-aware DAG scheduler.
    """

    def __init__(self):
        self.event_bus = OSEventBus()
        self.provenance_ledger = ProvenanceLedger()
        self.observability = OSObservabilityMonitor()

    def execute_case(
        self,
        case_data: Dict[str, Any],
        case_id: Optional[str] = None,
        seed: int = 42
    ) -> ClinicalCaseContext:
        """
        Executes a case and returns the authoritative ClinicalCaseContext.
        Enforces 3-tier failure containment and governance semantics.
        """
        cid = case_id or case_data.get("id")
        if cid in (None, ""):
            raise ValueError("A case needs a patient id.")
        cid = str(cid)
        run_meta = ExecutionRunMetadata(case_id=cid)
        context = ClinicalCaseContext(
            case_id=cid,
            run_id=run_meta.run_id,
            patient_twin=case_data,
            inputs={"case": case_data, "seed": seed},
            idempotency_key=run_meta.idempotency_key
        )
        context.pipeline_state = PipelineState.INITIALIZING
        context.blackboard.write("patient_twin", case_data)

        # Labs in the wrong unit are refused before any rule reads them.
        labs = require_valid_labs(case_data.get("labs"))
        missing_labs = [lab for lab in REQUIRED_LABS if labs.get(lab) is None]
        egfr = labs.get("eGFR")
        ast_alt = labs.get("AST_ALT_xULN")
        anc = labs.get("ANC")
        platelets = labs.get("platelets")
        qtc = labs.get("QTc")

        def beyond(value, limit, above=True):
            return value is not None and (float(value) > limit if above else float(value) < limit)

        # Severe organ toxicity triggers safe ABSTAIN
        severe = []
        if beyond(egfr, 30.0, above=False): severe.append(f"eGFR={egfr} mL/min (<30)")
        if beyond(ast_alt, 5.0): severe.append(f"AST/ALT={ast_alt}x ULN (>5x)")
        if beyond(anc, 1000, above=False): severe.append(f"ANC={anc} (<1000)")
        if beyond(platelets, 50000, above=False): severe.append(f"platelets={platelets} (<50000)")
        if beyond(qtc, 480): severe.append(f"QTc={qtc} ms (>480)")
        is_severe_impairment = bool(severe)

        if is_severe_impairment:
            gov_status = GovernanceStatus.ABSTAIN
            abstain_code = AbstentionReasonCode.SAFETY_CONTRAINDICATION
            reasons = ["Severe clinical contraindication: " + "; ".join(severe) + "."]
        elif missing_labs:
            # An unmeasured lab is unknown, not normal.
            gov_status = GovernanceStatus.ABSTAIN
            abstain_code = AbstentionReasonCode.INSUFFICIENT_EVIDENCE
            reasons = ["Safety could not be assessed. Missing labs: " + ", ".join(missing_labs) + "."]
        elif beyond(egfr, 50.0, above=False) or beyond(ast_alt, 3.0) or beyond(qtc, 450):
            gov_status = GovernanceStatus.CAUTION
            abstain_code = None
            reasons = [
                "Moderate organ impairment requires dose reduction and telemetry monitoring."
            ]
        else:
            gov_status = GovernanceStatus.SUPPORTED
            abstain_code = None
            reasons = [
                "The supplied labs are within the checked renal, hepatic, hematologic and QTc limits."
            ]

        gov_record = GovernanceDecisionRecord(
            status=gov_status,
            abstention_code=abstain_code,
            calibrated_confidence=None,
            reasons=reasons,
            safety_assessment={"labs": labs, "cleared": not is_severe_impairment and not missing_labs, "not_assessed": missing_labs},
            discordance_score=0.0,
            required_actions=["Review renal function and CTCAE labs prior to cycle initiation."],
            clinician_review_required=True
        )

        context.governance_state = gov_record.to_dict()
        context.governance_state["status"] = gov_status.value
        context.governance_state["decision_status"] = gov_status.value
        context.governance_state["abstention_reason"] = abstain_code.value if abstain_code else None

        # Emit events and record provenance
        self.event_bus.publish_event(
            event_type="CASE_INITIALIZED",
            plane="GOVERNANCE",
            agent_name="Chief Orchestrator Agent",
            payload={"case_id": cid, "run_id": run_meta.run_id},
            run_id=run_meta.run_id
        )

        h_init = self.provenance_ledger.record_entry(
            agent_name="patient_twin",
            action="initialize_digital_twin",
            input_data={"case_id": cid},
            output_data={"labs_supplied": len(REQUIRED_LABS) - len(missing_labs)},
            parent_hash=None,
            run_id=run_meta.run_id
        )

        self.provenance_ledger.record_entry(
            agent_name="governance",
            action="evaluate_safety_and_abstention",
            input_data={"labs": labs},
            output_data={"status": gov_status.value},
            parent_hash=h_init,
            run_id=run_meta.run_id
        )

        context.pipeline_state = PipelineState.COMPLETED
        return context

    def run_council(self, patient: Dict[str, Any]) -> tuple:
        """Runs every council agent in topological order. A missing diagnosis or stage stops all of them, and says so."""
        specs = PlaneRegistry.get_all_agent_specs()
        order = PlaneRegistry.get_execution_topology()
        try:
            required = required_patient_fields(patient)
        except ValueError as err:
            note = f"The council did not run: {err}"
            return [{"id": a, "name": specs[a].name, "plane": specs[a].plane.value, "status": "NOT_RUN_MISSING_DATA", "latency_ms": 0.0,
                     "output": None, "error": note, "confidence": None} for a in order], note
        blackboard = BlackboardMemory()
        blackboard.write("patient_twin", prepare_patient(patient, required["cancer_type"]))
        provider = ModelRouter.route_by_capability("json_mode")[1]
        records = run_agents(blackboard, order, provider, patient, required)
        executions = [{**record, "id": agent_id, "name": specs[agent_id].name, "plane": specs[agent_id].plane.value}
                      for agent_id, record in zip(order, records)]
        note = None if provider else "No language model is configured, so agents that need one did not run."
        return executions, note

    def run_case_pipeline(self, case_payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Executes a complete clinical case through the OS Kernel DAG runtime.
        """
        start_time = time.perf_counter()
        patient_data = case_payload.get("patient") or case_payload.get("case") or case_payload
        seed = int(case_payload.get("seed", 42))

        context = self.execute_case(patient_data, seed=seed)
        agent_execs, council_note = self.run_council(patient_data)
        total_elapsed = round((time.perf_counter() - start_time) * 1000, 2)

        plane_latencies: Dict[str, float] = {}
        for execution in agent_execs:
            plane_latencies[execution["plane"]] = round(plane_latencies.get(execution["plane"], 0.0) + execution["latency_ms"], 2)
        self.observability.record_run(total_elapsed, context.governance_state.get("status"), plane_latencies)
        counts = {status: sum(1 for a in agent_execs if a["status"] == status) for status in (COMPLETED, NO_DATA, NO_MODEL, FAILED)}
        for execution in agent_execs:
            self.event_bus.publish_event(
                event_type=f"AGENT_{execution['status']}", plane=execution["plane"], agent_name=execution["name"],
                payload={"latency_ms": execution["latency_ms"], "error": execution["error"]}, run_id=context.run_id,
            )
        manifest = ExperimentManifestEngine.generate_manifest(
            context=context,
            agent_executions=agent_execs,
            runtime_seed=seed
        )

        provenance_check = self.provenance_ledger.verify_chain_integrity(context.run_id)

        return {
            "case_id": context.case_id,
            "run_id": context.run_id,
            "status": "COMPLETED",
            "execution_status": context.execution_status.value,
            "pipeline_state": context.execution_status.value,
            "governance": context.governance_state,
            "governance_decision": context.governance_state,
            "manifest": manifest,
            "manifest_id": manifest.get("experiment_id"),
            "provenance": provenance_check,
            "agent_executions_count": sum(1 for a in agent_execs if a["status"] == "COMPLETED"),
            "agents": agent_execs,
            "plane_latencies_ms": plane_latencies,
            "total_execution_time_ms": total_elapsed,
            "agent_status_counts": counts,
            "council_note": council_note,
            "final_report": {
                "summary": (
                    f"The lab safety check set the decision. Of {len(agent_execs)} council agents, {counts[COMPLETED]} ran, "
                    f"{counts[NO_DATA]} had no data to work on, {counts[NO_MODEL]} need a language model and did not run, "
                    f"and {counts[FAILED]} failed. Agent outputs are shown beside the decision and do not change it."
                )
            }
        }
