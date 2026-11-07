from backend.python.compute.ai_runtime.agents.instances.base import BaseClinicalAgent
from backend.python.compute.ai_runtime.cair import ClinicalAIRuntime

class ExplainabilityAgent(BaseClinicalAgent):
  """
  Governance: Generates clinician-friendly explanation trees.
  """
  def __init__(self):
    super().__init__("Explainability Agent", "Governance")
    self.data_sources = ["Causal Pathway Maps"]

  def initialize(self, blackboard):
    self.twin = blackboard.read("patient_twin") or {}
    self.paths = blackboard.read("kg_pathways") or []

  def plan(self, blackboard):
    pass

  def execute(self, blackboard):
    top_drugs = blackboard.read("DRUG_SENSITIVITY_SCORES") or []
    drug = top_drugs[0].get("drug") if top_drugs else None
    prompt = f"Explain the evidence for and against {drug} for this patient, using only these pathways: {str(self.paths)}"
    res = ClinicalAIRuntime.generate_structured_response(
      prompt, 
      capability="json_mode", 
      system_instruction="You are the Explainability Agent."
    )
    self.rationale = res
    # A model's own statement of confidence is not a measurement, so none is reported.

  def reflect(self, blackboard):
    pass

  def publish(self, blackboard):
    blackboard.write("explainability_rationale", self.rationale)
    blackboard.add_contribution(self.name, self.rationale)
