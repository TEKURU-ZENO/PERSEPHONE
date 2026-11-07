"""
backend/python/tests/scientific/test_agents_run.py

The OS pipeline runs the council agents, each status says what really happened, no unmeasured confidence is
reported, and labs in the wrong unit are refused everywhere they enter.
"""

import re
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.python.compute.ai_runtime.agents import runner
from backend.python.compute.ai_runtime.agents.blackboard import BlackboardMemory
from backend.python.compute.clinical_evidence.lab_units import LAB_SPECS, check_labs, require_valid_labs
from backend.python.compute.governance.registry import GovernanceRegistry
from backend.python.compute.os.kernel import PersephoneKernel

ROOT = Path(__file__).resolve().parents[4]
HEALTHY = {"eGFR": 75.0, "AST_ALT_xULN": 1.0, "bilirubin_xULN": 0.8, "ANC": 2400, "platelets": 210000, "QTc": 420}
PATIENT = {"id": "example", "cancer_type": "Non-Small Cell Lung Cancer", "stage": "Stage IV", "variants": ["EGFR L858R"], "labs": HEALTHY}


def without_model():
    return patch("backend.python.compute.ai_runtime.router.router.ModelRouter.route_by_capability", return_value=(None, None))


def test_pipeline_runs_agents_without_a_model():
    with without_model():
        result = PersephoneKernel().run_case_pipeline({"patient": PATIENT})
    statuses = {a["id"]: a["status"] for a in result["agents"]}
    assert len(statuses) == 20
    assert result["agent_executions_count"] == sum(s == runner.COMPLETED for s in statuses.values()) > 0
    for needs_model in ("evidence", "graph_rag", "explainability", "report"):
        assert statuses[needs_model] == runner.NO_MODEL
    assert statuses["safety"] == runner.COMPLETED
    assert statuses["genomics"] == runner.COMPLETED
    assert result["council_note"]
    assert "ran" in result["final_report"]["summary"]
    assert set(result["plane_latencies_ms"]) <= {"PATIENT", "SCIENTIFIC", "CLINICAL", "EVIDENCE", "GOVERNANCE"}


def test_only_measured_confidence_is_reported():
    with without_model():
        result = PersephoneKernel().run_case_pipeline({"patient": PATIENT})
    assert all(a["confidence"] is None for a in result["agents"])
    assert result["governance"]["confidence"] is None


def test_missing_diagnosis_stops_the_council_and_says_why():
    patient = {k: v for k, v in PATIENT.items() if k != "cancer_type"}
    with without_model():
        result = PersephoneKernel().run_case_pipeline({"patient": patient})
    assert result["agent_executions_count"] == 0
    assert all(a["status"] == "NOT_RUN_MISSING_DATA" for a in result["agents"])
    assert "cancer type" in result["council_note"]


def test_an_agent_that_had_no_data_is_not_counted_as_run():
    assert runner._said_not_run({"status": "not run: no model parameters"})
    assert runner._said_not_run({"status": "NO_DRUG"})
    assert not runner._said_not_run({"status": "APPROVED"})
    assert runner._said_not_run({"hazard_ratio": None, "cohort_size": None, "qualification": "Research simulation"})
    assert not runner._said_not_run({"hazard_ratio": 0.8, "qualification": "Research simulation"})


def test_a_failing_agent_is_recorded_and_the_rest_still_run():
    class Broken:
        name, classification, confidence, execution_time_ms = "Broken", "Test", None, 0.0

        def run_lifecycle(self, board):
            raise RuntimeError("boom")

    with patch.object(runner.AgentRegistry, "get_agent_class", side_effect=lambda name: Broken if name == "broken" else runner.AgentRegistry._REGISTRY.get(name)):
        board = BlackboardMemory()
        board.write("patient_twin", runner.prepare_patient(PATIENT, PATIENT["cancer_type"]))
        records = runner.run_agents(board, ["broken", "orchestrator"], None, PATIENT, None)
    assert records[0]["status"] == runner.FAILED and "boom" in records[0]["error"]
    assert records[1]["status"] == runner.COMPLETED


@pytest.mark.parametrize("name,value,hint", [
    ("platelets", 210, "×10⁹/L"),
    ("ANC", 2.4, "×10⁹/L"),
    ("QTc", 0.42, "seconds"),
    ("AST_ALT_xULN", 250, "U/L"),
    ("bilirubin_xULN", 120, "µmol/L"),
])
def test_wrong_units_are_refused_with_the_likely_cause(name, value, hint):
    values, problems = check_labs({**HEALTHY, name: value})
    assert name not in values
    assert len(problems) == 1 and hint in problems[0]


def test_healthy_labs_pass_and_text_becomes_numbers():
    assert require_valid_labs({**HEALTHY, "eGFR": "75"})["eGFR"] == 75.0
    assert require_valid_labs({}) == {}
    with pytest.raises(ValueError):
        require_valid_labs({"eGFR": "high"})


def test_pipeline_and_safety_rules_refuse_wrong_units():
    patient = {**PATIENT, "labs": {**HEALTHY, "platelets": 210}}
    with pytest.raises(ValueError, match="platelets"):
        PersephoneKernel().run_case_pipeline({"patient": patient})
    with pytest.raises(ValueError, match="platelets"):
        GovernanceRegistry.evaluate_safety(patient, "Osimertinib")


def test_the_patient_form_uses_the_same_limits():
    form = (ROOT / "frontend/apps/dashboard/src/components/patient-entry/PatientEntry.js").read_text(encoding="utf-8")
    for name, spec in LAB_SPECS.items():
        line = next(l for l in form.splitlines() if f"key: '{name}'" in l)
        assert float(re.search(r"low: ([\d.]+)", line).group(1)) == spec.low, name
        assert float(re.search(r"high: ([\d.]+)", line).group(1)) == spec.high, name


def test_governance_score_is_labelled_as_rule_based():
    from backend.python.compute.governance.uncertainty.confidence import UncertaintyDecomposer
    profile = UncertaintyDecomposer.decompose_uncertainty(evidence_count=4, multimodal_discordance=0.0, drift_psi=0.0)
    assert "calibrated_confidence" not in profile
    assert "Not a probability" in profile["rule_score_notice"]
