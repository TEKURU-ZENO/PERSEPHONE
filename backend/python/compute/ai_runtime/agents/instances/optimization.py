from backend.python.compute.ai_runtime.agents.instances.base import BaseClinicalAgent
from backend.python.compute.ai_runtime.skills.optimization.policy import OptimizationPolicySkill
from backend.python.compute.common.models.patient import PatientTwin

class OptimizationAgent(BaseClinicalAgent):
  """
  Decision: Benchmarks RL policies (Actor-Critic vs DQN) to determine the best treatment strategy.
  """
  def __init__(self):
    super().__init__("Optimization Agent", "Decision")
    self.data_sources = ["OptimizationPolicySkill", "PyTorch Actor-Critic Engine"]

  def initialize(self, blackboard):
    self.patient_data = blackboard.read("patient_twin") or {}

  def plan(self, blackboard):
    pass

  def execute(self, blackboard):
    # A policy benchmark needs parameters fitted to this patient.
    params = self.patient_data.get("modelParams") or self.patient_data.get("model_params")
    self.opt_data = None
    if params:
      twin = PatientTwin(
        patient_id=self.patient_data.get("id"),
        name=self.patient_data.get("name"),
        stage=self.patient_data.get("stage"),
        diagnosis=self.patient_data.get("diagnosis"),
        model_params=params
      )
      self.opt_data = OptimizationPolicySkill.benchmark_policies(twin)

  def reflect(self, blackboard):
    pass

  def publish(self, blackboard):
    if self.opt_data is None:
      blackboard.add_contribution(self.name, {"status": "not run", "reason": "No fitted model parameters for this patient."})
      return
    blackboard.write("optimization_results", self.opt_data)
    blackboard.add_contribution(self.name, {"bestStrategy": self.opt_data.get("bestStrategy")})
