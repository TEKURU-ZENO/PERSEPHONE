from backend.python.compute.ai_runtime.agents.instances.base import BaseClinicalAgent

class ChiefOrchestratorAgent(BaseClinicalAgent):
  """
  Marks the start of a council run. The agent order is fixed in the runtime.
  """
  def __init__(self):
    super().__init__("Chief Orchestrator", "Coordination")
    self.data_sources = ["Blackboard State"]

  def execute(self, blackboard):
    pass

  def publish(self, blackboard):
    patient = blackboard.read("patient_twin") or {}
    blackboard.add_contribution(self.name, {"patient_id": patient.get("id"), "variants": patient.get("variants")})
