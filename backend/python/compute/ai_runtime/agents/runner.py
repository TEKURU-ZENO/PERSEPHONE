"""
backend/python/compute/ai_runtime/agents/runner.py

Runs council agents in a fixed order and records what each actually did. The OS pipeline and the tumor board
both use it, so an agent's status means the same thing in both places.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.python.compute.ai_runtime.agents.blackboard import BlackboardMemory
from backend.python.compute.ai_runtime.agents.registry import AgentRegistry
from backend.python.compute.ai_runtime.registry.providers import NoModelConfigured
from backend.python.compute.clinical_evidence.patient_input import raw_patient_variants

COMPLETED = "COMPLETED"
FAILED = "FAILED"
NO_DATA = "NO_DATA"
NO_MODEL = "NOT_RUN_NO_MODEL"
NOT_REGISTERED = "NOT_REGISTERED"
NOTICE_KEYS = {"qualification", "notice", "disclaimer"}


def prepare_patient(patient: Dict[str, Any], diagnosis: Optional[str]) -> Dict[str, Any]:
    """Agents look variants up by gene name, while the dashboard sends full variant records."""
    raw_variants = raw_patient_variants(patient) or []
    gene_names = [v.get("gene", str(v)) if isinstance(v, dict) else v for v in raw_variants]
    return {**patient, "diagnosis": patient.get("diagnosis", diagnosis), "variants": gene_names, "variantDetails": raw_variants}


def _said_not_run(output: Any) -> bool:
    """An agent that had no data says so, or returns only empty fields. Either way it did not do the work."""
    if not isinstance(output, dict):
        return False
    if str(output.get("status", "")).lower().startswith(("not run", "no_", "no record")):
        return True
    # A fixed notice such as a qualification is not a result.
    results = {key: value for key, value in output.items() if key not in NOTICE_KEYS}
    return bool(results) and all(value in (None, "", [], {}) for value in results.values())


def _evidence_through_pipeline(blackboard: BlackboardMemory, patient: Dict[str, Any], required: Dict[str, Any]) -> Dict[str, Any]:
    """With a model, the evidence agent answers through the evidence pipeline, so its answer is grounded and gated."""
    from backend.python.compute.clinical_evidence.schemas import PatientClinicalProfile
    from backend.python.compute.evidence_rag import EvidencePipeline

    profile = PatientClinicalProfile(
        patient_id=patient.get("id"),
        cancer_type=required["cancer_type"],
        stage=required["stage"],
        somatic_mutations=required["somatic_mutations"],
        germline_variants=patient.get("germline_variants", []),
        prior_therapies=patient.get("prior_therapies", patient.get("priorTherapies", [])),
        allergies_hypersensitivities=patient.get("allergies_hypersensitivities", []),
        organ_function=patient.get("organ_function") or patient.get("organFunction") or patient.get("labs") or {},
        current_medications=patient.get("current_medications", patient.get("currentMedications", [])),
    )
    dag = EvidencePipeline().run(profile)
    recommendation = dag.recommendation.model_dump(mode="json")
    blackboard.write("evidence_dag", dag.model_dump(mode="json"))
    blackboard.write("llm_evidence_recommendation", recommendation)
    blackboard.write("literature_evidence", recommendation)
    return recommendation


def run_agents(blackboard: BlackboardMemory, names: List[str], provider: Optional[str], patient: Dict[str, Any], required: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    One record per agent: status, time, what it returned and any error. Confidence is reported only if an agent
    measured it. An agent that needs a language model is not run without one, and says so.
    """
    records = []
    for name in names:
        agent_class = AgentRegistry.get_agent_class(name)
        if agent_class is None:
            records.append({"id": name, "name": name, "status": NOT_REGISTERED, "latency_ms": 0.0, "output": None, "error": None, "confidence": None})
            continue
        agent = agent_class()
        output, error, gate_blocked = None, None, False
        try:
            if name == "evidence" and provider and provider != "test-double" and required:
                output = _evidence_through_pipeline(blackboard, patient, required)
                gate_blocked = not output.get("safety_gate_passed", True)
                status = COMPLETED
            else:
                agent.run_lifecycle(blackboard)
                contributions = blackboard.read("agent_contributions") or []
                output = next((c["payload"] for c in reversed(contributions) if c["agent"] == agent.name), None)
                status = NO_DATA if _said_not_run(output) else COMPLETED
        except NoModelConfigured:
            status = NO_MODEL
            error = "No language model is configured, so this agent did not run."
        except Exception as err:
            status = FAILED
            error = f"{type(err).__name__}: {err}"
        records.append({
            "id": name, "name": agent.name, "classification": agent.classification, "status": status,
            "latency_ms": round(agent.execution_time_ms, 2), "output": output, "error": error,
            "gate_blocked": gate_blocked, "confidence": agent.confidence,
        })
    return records
