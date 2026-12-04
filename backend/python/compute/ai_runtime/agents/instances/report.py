from backend.python.compute.ai_runtime.agents.instances.base import BaseClinicalAgent
from backend.python.compute.ai_runtime.cair import ClinicalAIRuntime


class ClinicalReportAgent(BaseClinicalAgent):
  """
  Governance: Formats the final Tumor Board presentation brief strictly bound
  to the authoritative GovernanceDecisionRecord (cannot override governance).
  """
  def __init__(self):
    super().__init__("Clinical Report", "Governance")
    self.data_sources = ["GOVERNANCE_DECISION", "Blackboard Contributions"]

  def initialize(self, blackboard):
    self.contribs = blackboard.read("agent_contributions") or []
    self.governance_decision = blackboard.read("GOVERNANCE_DECISION") or {}

  def plan(self, blackboard):
    pass

  def execute(self, blackboard):
    gov_status = self.governance_decision.get("decision_status") or self.governance_decision.get("status") or "ABSTAIN"
    prompt = (
      f"Summarize final Tumor Board Report strictly adhering to authoritative governance verdict "
      f"'{gov_status}' (reasons: {self.governance_decision.get('reasons', [])}) and contributions: {str(self.contribs)}"
    )
    res = ClinicalAIRuntime.generate_structured_response(
      prompt,
      capability="json_mode",
      system_instruction=(
        "You are the Clinical Report Agent. You must report the exact authoritative governance "
        "verdict and may never upgrade or override an ABSTAIN or CAUTION decision."
      ),
    )
    if isinstance(res, dict):
      res["authoritative_governance_status"] = gov_status
      res["clinician_review_required"] = True
    self.report = res

  def reflect(self, blackboard):
    pass

  def publish(self, blackboard):
    blackboard.write("final_report", self.report)
    blackboard.add_contribution(self.name, self.report)
