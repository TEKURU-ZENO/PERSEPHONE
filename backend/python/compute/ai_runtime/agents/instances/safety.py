from backend.python.compute.ai_runtime.agents.instances.base import BaseClinicalAgent
from backend.python.compute.governance.registry import GovernanceRegistry

class SafetyAgent(BaseClinicalAgent):
  """
  Decision: Runs the organ function rules and contraindication checks on the patient's own labs.
  """
  def __init__(self):
    super().__init__("Safety Agent", "Decision")
    self.data_sources = ["ClinicalRulesEvaluator", "ContraindicationsEvaluator"]

  def initialize(self, blackboard):
    self.patient = blackboard.read("patient_twin") or {}
    top_drugs = blackboard.read("DRUG_SENSITIVITY_SCORES") or []
    self.drug = top_drugs[0].get("drug") if top_drugs else None

  def execute(self, blackboard):
    self.result = GovernanceRegistry.evaluate_safety(self.patient, self.drug)

  def publish(self, blackboard):
    rules = self.result["clinical_rules"]
    contra = self.result["contraindications"]
    if not rules["status"] == "FAILED" and rules["not_assessed"]:
      status = "NOT_ASSESSED"
    elif rules["status"] == "FAILED" or contra["has_contraindications"]:
      status = "BLOCKED"
    elif not self.drug:
      status = "NO_DRUG"
    else:
      status = "APPROVED"
    audit = {
      "status": status,
      "drug": self.drug,
      "notAssessed": rules["not_assessed"],
      "violations": rules["violations"],
      "cautions": rules["cautions"],
      "contraindications": contra["contraindications"]
    }
    blackboard.write("safety_audits", [audit])
    blackboard.add_contribution(self.name, {"status": status, "drug": self.drug, "notAssessed": rules["not_assessed"],
                                            "violationCount": len(rules["violations"])})
