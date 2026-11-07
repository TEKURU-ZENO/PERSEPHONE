import time
from backend.python.compute.ai_runtime.agents.blackboard import BlackboardMemory
from backend.python.compute.ai_runtime.agents.bus import AgentEventBus
from backend.python.compute.ai_runtime.agents.runner import COMPLETED, FAILED, NO_DATA, NO_MODEL, NOT_REGISTERED, prepare_patient, run_agents
from backend.python.compute.ai_runtime.router.router import ModelRouter
from backend.python.compute.clinical_evidence.patient_input import required_patient_fields

NO_MODEL_NOTICE = "No language model is configured, so the council did not run. Choose a provider and add its API key, or run Ollama."
TRANSCRIPT_NOTICE = "Agents run in a fixed order. Each entry shows what that agent returned for this patient. It is not a discussion between agents."


def _describe(contribution, error):
  """Plain summary of one agent's output, with nothing added."""
  parts = [f"Error: {error}"] if error else []
  if isinstance(contribution, dict):
    parts += [f"{key}: {value}" for key, value in contribution.items() if value not in (None, "", [], {})]
  elif contribution:
    parts.append(str(contribution))
  return "; ".join(parts)[:600] or "Returned no output."


class AgentCouncilRuntime:
  """
  Orchestrator coordinates debate execution cycles for the Agent Council.
  """
  @staticmethod
  def run_debate(patient_raw_data=None, mode="rule-based"):
    required = required_patient_fields(patient_raw_data)
    blackboard = BlackboardMemory()
    bus = AgentEventBus()
    provider = ModelRouter.route_by_capability("json_mode")[1]
    if provider is None:
      return {
        "mode": mode,
        "debateTranscript": [],
        "agentMetrics": [],
        "consensusStatus": "unavailable",
        "finalDecision": {"recommendation": NO_MODEL_NOTICE, "confidence": None},
        "failedAgents": [],
        "provider": None,
        "notice": NO_MODEL_NOTICE
      }

    blackboard.write("patient_twin", prepare_patient(patient_raw_data, required["cancer_type"]))

    agent_names = [
      "orchestrator", "patient_twin", "simulation",
      "kg", "graph_rag", "evidence", "memory",
      "genomics", "pharmacology", "clinical_trials", "monitoring",
      "response_intelligence", "counterfactual", "research_intelligence",
      "optimization", "safety", "validation", "governance", "explainability", "report"
    ]

    records = run_agents(blackboard, agent_names, provider if mode in ("llm_gate", "llm + gate") else None, patient_raw_data, required)
    symbols = {COMPLETED: "✓", FAILED: "✘", NO_DATA: "–", NO_MODEL: "–", NOT_REGISTERED: "–"}
    agent_metrics = [{
      "agent": r["name"], "classification": r.get("classification"), "runStatus": r["status"],
      "status": "🛡️" if r.get("gate_blocked") else symbols[r["status"]],
      "confidence": r["confidence"], "latencyMs": r["latency_ms"],
    } for r in records if r["status"] != NOT_REGISTERED]
    transcript = [{"agent": r["name"], "classification": r.get("classification"), "message": _describe(r["output"], r["error"])}
                  for r in records if r["status"] != NOT_REGISTERED]
    failed_agents = [{"agent": r["name"], "error": r["error"]} for r in records if r["status"] == FAILED]

    # Reflection Layer & Consensus Builder
    safety_data = blackboard.read("safety_audits") or []
    safety_status = safety_data[0].get("status") if safety_data else None
    validation_data = blackboard.read("validation_scorecard") or {}
    r2_fit = validation_data.get("R2")
    gov_status = (blackboard.read("GOVERNANCE_DECISION") or {}).get("decision_status")

    consensus_status = "online"
    if gov_status == "ABSTAIN" or safety_status == "NOT_ASSESSED":
      consensus_status = "abstained"
    elif safety_status != "APPROVED" or gov_status == "CONTRAINDICATED":
      consensus_status = "offline"
    elif failed_agents or (r2_fit is not None and r2_fit < 0.70) or gov_status == "CAUTION_OVERRIDE":
      consensus_status = "degraded"

    return {
      "mode": mode,
      "debateTranscript": transcript,
      "agentMetrics": agent_metrics,
      "consensusStatus": consensus_status,
      "finalDecision": blackboard.read("final_report") or {"recommendation": "No report was produced."},
      "failedAgents": failed_agents,
      "provider": provider,
      "notice": TRANSCRIPT_NOTICE
    }
