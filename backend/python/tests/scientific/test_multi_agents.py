import unittest
from backend.python.compute.clinical_evidence.patient_input import required_patient_fields
from backend.python.compute.ai_runtime.agents.blackboard import BlackboardMemory
from backend.python.compute.ai_runtime.agents.bus import AgentEventBus
from backend.python.compute.ai_runtime.skills.simulation.solver import SimulationSolverSkill
from backend.python.compute.ai_runtime.agents.runtime import AgentCouncilRuntime

class TestClinicalMultiAgents(unittest.TestCase):
  def test_blackboard_read_write(self):
    bb = BlackboardMemory()
    bb.write("patient_twin", {"id": "patient-a", "name": "Elena"})
    data = bb.read("patient_twin")
    self.assertEqual(data["id"], "patient-a")

  def test_event_bus_publishing(self):
    bus = AgentEventBus()
    events_triggered = []
    bus.subscribe(lambda event_type, source, payload: events_triggered.append(event_type))
    bus.publish_event("PATIENT_UPDATED", "patient_twin")
    self.assertEqual(events_triggered[0], "PATIENT_UPDATED")

  def test_simulation_skill_exec(self):
    # Mock patient dict for simulation skill call
    class DummyPatient:
      def __init__(self):
        self.patient_id = "patient-a"
        self.name = "Elena"
        self.stage = "III"
        self.diagnosis = "Ovarian Cancer"
        
    p = DummyPatient()
    sim = SimulationSolverSkill.run_simulation(p, "mtd")
    self.assertTrue(sim.time_to_progression > 0)

  def test_agent_council_debate_execution(self):
    res = AgentCouncilRuntime.run_debate({"id": "patient-a", "diagnosis": "Ovarian Cancer", "stage": "Stage III", "variants": ["BRCA1"]})
    self.assertEqual(len(res["debateTranscript"]), 20) # 20 agents
    self.assertEqual(len(res["agentMetrics"]), 20)
    self.assertTrue(res["consensusStatus"] in ["online", "degraded", "offline", "abstained"])

  def test_missing_patient_fields_are_an_error_not_a_default(self):
    for patient in (None, {}, {"diagnosis": "NSCLC", "stage": "Stage IV"}, {"diagnosis": "NSCLC", "variants": []}, {"stage": "Stage IV", "variants": []}):
      with self.assertRaises(ValueError):
        AgentCouncilRuntime.run_debate(patient)

  def test_council_output_does_not_describe_another_disease(self):
    res = AgentCouncilRuntime.run_debate({"diagnosis": "Colorectal Cancer", "stage": "Stage IV", "variants": ["KRAS G12D"]})
    self.assertEqual(res["provider"], "test-double")
    self.assertIn("what that agent returned", res["notice"])
    text = " ".join(line["message"] for line in res["debateTranscript"])
    for word in ("BRCA1", "Olaparib", "18% TTP", "Hallucination checks passed"):
      self.assertNotIn(word, text)

  def test_dashboard_variant_records_do_not_break_agents(self):
    res = AgentCouncilRuntime.run_debate({"diagnosis": "HGSOC", "stage": "IIIC", "variants": [{"gene": "BRCA1", "variant": "c.1961delA"}]})
    self.assertEqual(res["failedAgents"], [])
    self.assertEqual(res["consensusStatus"] in ("online", "degraded", "offline", "abstained"), True)

  def test_failed_agent_is_reported_and_degrades_consensus(self):
    res = AgentCouncilRuntime.run_debate({"diagnosis": "Colorectal Cancer", "stage": "IV", "variants": ["KRAS G12D"]})
    if res["failedAgents"]:
      self.assertNotEqual(res["consensusStatus"], "online")

  def test_dashboard_patients_use_their_own_variants(self):
    patient = {"diagnosis": "NSCLC", "stage": "IV", "genomics": {"variants": [{"gene": "EGFR", "variant": "L858R"}]}}
    self.assertEqual(required_patient_fields(patient)["somatic_mutations"], ["EGFR L858R"])
    transcript = AgentCouncilRuntime.run_debate(patient)["debateTranscript"]
    twin = next(line["message"] for line in transcript if line["agent"] == "Patient Twin")
    self.assertIn("EGFR", twin)
    self.assertNotIn("BRCA1", twin)

  def test_object_variants_are_named(self):
    fields = required_patient_fields({"diagnosis": "HGSOC", "stage": "IIIC", "variants": [{"gene": "BRCA1", "variant": "c.1961delA"}]})
    self.assertEqual(fields["somatic_mutations"], ["BRCA1 c.1961delA"])

if __name__ == '__main__':
  unittest.main()
