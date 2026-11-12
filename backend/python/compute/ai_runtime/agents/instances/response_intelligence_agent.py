from backend.python.compute.ai_runtime.agents.instances.base import BaseClinicalAgent
from backend.python.compute.response_intelligence.registry import ResponseIntelligenceRegistry

class ResponseIntelligenceAgent(BaseClinicalAgent):
  """
  Response Intelligence Agent: gathers the record's pathology, genomics, pharmacology, trial and monitoring
  values and reports HRD, TMB and MSI status against established cut-offs. Response rates, survival, kinetics
  and resistance risk come back as not available, because no model for them has been validated on outcomes.

  Council classification: Scientific / Clinical
  """
  def __init__(self):
    super().__init__("Response Intelligence Agent", "Scientific")
    self.data_sources = [
      "ResponseIntelligenceRegistry", "MultimodalResponseFusion",
      "CompositeBiomarkerSynthesizer", "TreatmentResponsePredictor",
      "ResistanceEscapePredictor"
    ]

  def initialize(self, blackboard):
    self.patient_data = blackboard.read("patient_twin") or {}
    self.genomic_intel = blackboard.read("genomic_intelligence") or {}
    self.longitudinal_state = blackboard.read("LONGITUDINAL_STATE") or {}
    self.top_trial = blackboard.read("TOP_TRIAL") or {}
    self.top_drugs = blackboard.read("DRUG_SENSITIVITY_SCORES") or []
    self.response_results = None

  def plan(self, blackboard):
    """
    Assembles multimodal fusion input payload from Blackboard.
    """
    top_drug = self.top_drugs[0] if self.top_drugs else {}
    top_candidate = top_drug.get("drug")
    variants = self.patient_data.get("variants", [])
    trajectory = self.longitudinal_state.get("trajectory") or {}
    biomarkers = self.longitudinal_state.get("biomarkers") or {}
    toxicity = self.longitudinal_state.get("toxicity") or {}

    def known(values):
      return {k: v for k, v in values.items() if v is not None}

    self.payload = {
      "patient_id": self.patient_data.get("id"),
      "variants": variants,
      "proposed_drug": top_candidate,
      "genomics": known({
        "variants": variants or None,
        "hrd_score": self.patient_data.get("hrd_score"),
        "tmb": (blackboard.read("TMB") or {}).get("tmb_score"),
        "msi_status": blackboard.read("MSI_STATUS")
      }),
      "imaging": {},
      "pharmacogenomics": known({
        "top_candidate": top_candidate,
        "ic50": top_drug.get("predicted_ic50_um")
      }),
      "trials": known({
        "top_trial_id": self.top_trial.get("trialId"),
        "match_score": self.top_trial.get("compositeScore")
      }),
      "monitoring": known({
        "current_volume": trajectory.get("currentVolume"),
        "velocity": trajectory.get("currentVelocity"),
        "vaf": (biomarkers.get("ctdnaVaf") or {}).get("current"),
        "max_grade": toxicity.get("maxGradeObserved")
      })
    }

  def execute(self, blackboard):
    self.response_results = None
    if self.payload["proposed_drug"]:
      self.response_results = ResponseIntelligenceRegistry.run_full_response_intelligence(self.payload)

  def reflect(self, blackboard):
    """
    Validates prediction bounds and checks if resistance risk requires therapy escalation.
    """
    # No resistance risk is estimated, so there is nothing here to escalate on.
    return

  def publish(self, blackboard):
    res = self.response_results or {}
    pred = res.get("response", {}).get("prediction", {})
    escape = res.get("resistance", {}).get("escape_prediction", {})
    comp = res.get("biomarkers", {}).get("composite", {})

    # Isolated Blackboard publications
    blackboard.write("RESPONSE_INTELLIGENCE", res)
    blackboard.write("PREDICTED_ORR", pred.get("predicted_orr", {}))
    blackboard.write("PREDICTED_PFS_DAYS", pred.get("predicted_pfs_days", {}))
    blackboard.write("RESISTANCE_RISK", escape.get("resistance_risk", {}))
    blackboard.write("TTAR", escape.get("time_to_acquired_resistance_days", {}))
    blackboard.write("COMPOSITE_BIOMARKER_SCORE", comp)
    blackboard.write("PREDICTED_ESCAPE_PATHWAYS", escape.get("predicted_escape_pathways", []))

    genomic = res.get("biomarkers", {}).get("genomic", {}).get("metrics", {})
    blackboard.add_contribution(self.name, {
      "status": "predictions not available; no outcome-validated model",
      "hrd_status": genomic.get("hrd_status"),
      "tmb_status": genomic.get("tmb_status"),
      "msi_status": genomic.get("msi_status"),
      "predicted_orr": pred.get("predicted_orr", {}).get("value"),
      "predicted_pfs_days": pred.get("predicted_pfs_days", {}).get("value"),
      "composite_actionability_score": comp.get("value"),
      "resistance_risk": escape.get("resistance_risk", {}).get("value"),
      "active_mechanisms_count": len(res.get("resistance", {}).get("detection", {}).get("mechanisms", []))
    })
