from backend.python.compute.ai_runtime.agents.instances.base import BaseClinicalAgent
from backend.python.compute.ai_runtime.skills.simulation.solver import SimulationSolverSkill
from backend.python.compute.common.models.patient import PatientTwin

class SimulationAgent(BaseClinicalAgent):
  """
  Simulation: Runs continuous mechanistic RK4 models.
  """
  def __init__(self):
    super().__init__("Simulation Agent", "Simulation")
    self.data_sources = ["SimulationSolverSkill", "RK4 Solver Engine"]

  def initialize(self, blackboard):
    self.patient_data = blackboard.read("patient_twin") or {}

  def plan(self, blackboard):
    pass

  def execute(self, blackboard):
    # A simulation needs parameters fitted to this patient.
    params = self.patient_data.get("modelParams") or self.patient_data.get("model_params")
    self.sim_data = None
    if params:
      twin = PatientTwin(
        patient_id=self.patient_data.get("id"),
        name=self.patient_data.get("name"),
        stage=self.patient_data.get("stage"),
        diagnosis=self.patient_data.get("diagnosis"),
        model_params=params
      )
      self.sim_data = SimulationSolverSkill.run_simulation(twin, "mtd")

  def reflect(self, blackboard):
    pass

  def publish(self, blackboard):
    if self.sim_data is None:
      blackboard.add_contribution(self.name, {"status": "not run", "reason": "No fitted model parameters for this patient."})
      return
    blackboard.write("simulation_results", self.sim_data.to_json())
    blackboard.add_contribution(self.name, {
      "timeToProgressionDays": self.sim_data.time_to_progression,
      "maxToxicity": self.sim_data.max_toxicity
    })
