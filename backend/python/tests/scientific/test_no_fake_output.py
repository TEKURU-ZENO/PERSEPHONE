"""
backend/python/tests/scientific/test_no_fake_output.py

Removed fakes must stay removed: no mock provider, and no scientific function that ignores its input.
"""

import ast
import importlib
from pathlib import Path

import pytest

from backend.python.compute.ai_runtime.agents.blackboard import BlackboardMemory
from backend.python.compute.ai_runtime.agents.instances.safety import SafetyAgent
from backend.python.compute.ai_runtime.agents.runtime import AgentCouncilRuntime
from backend.python.compute.ai_runtime.cair import ClinicalAIRuntime
from backend.python.compute.ai_runtime.registry.providers import NoModelConfigured, ProviderRegistry
from backend.python.compute.ai_runtime.router.router import ModelRouter
from backend.python.compute.genomics.pathway_enrichment import PathwayEnrichmentEngine
from backend.python.compute.genomics.registry import GenomicsRegistry
from backend.python.compute.governance.safety.clinical_rules import ClinicalRulesEvaluator
from backend.python.compute.monitoring.monitor import ClinicalMonitor
from backend.python.compute.monitoring.timeline import PatientTimeline
from backend.python.compute.os.contracts.case import CaseSchemaValidator
from backend.python.compute.os.kernel import PersephoneKernel
from backend.python.compute.registry import ComputeRegistry

COMPUTE = Path(__file__).resolve().parents[2] / "compute"
PATIENT = {"diagnosis": "Colorectal Cancer", "stage": "Stage IV", "variants": ["KRAS G12D"]}


@pytest.fixture
def no_model(monkeypatch):
    monkeypatch.setattr(ProviderRegistry, "_ACTIVE_PROVIDER", None)
    monkeypatch.setattr(ProviderRegistry, "_KEYS", {name: None for name in ProviderRegistry._KEYS})


def test_council_says_when_no_model_is_configured(no_model):
    result = AgentCouncilRuntime.run_debate(PATIENT)
    assert result["consensusStatus"] == "unavailable"
    assert result["debateTranscript"] == []
    assert "No language model" in result["finalDecision"]["recommendation"]


def test_runtime_refuses_without_a_model(no_model):
    assert ModelRouter.route_by_capability("json_mode") == (None, None)
    with pytest.raises(NoModelConfigured):
        ClinicalAIRuntime.generate_structured_response("anything")
    assert "No language model" in ComputeRegistry.run_ai_generate({"prompt": "anything"})["error"]
    with pytest.raises(NoModelConfigured):
        ProviderRegistry.get_provider()


@pytest.mark.parametrize("module", [
    "multimodal.registry", "ai_runtime.providers.mock", "clinical_validation.statistics.paired_ttest",
    "clinical_validation.ablation.ablation_runner", "clinical_validation.calibration.loader", "governance.monitoring.performance",
])
def test_fake_modules_stay_removed(module):
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(f"backend.python.compute.{module}")


def test_no_scientific_function_ignores_its_input():
    """A function that takes data and returns only fixed numbers is the fake a paired t-test once was here."""
    offenders = []
    for path in COMPUTE.rglob("*.py"):
        for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8", errors="ignore"))):
            if not isinstance(fn, ast.FunctionDef):
                continue
            args = {a.arg for a in fn.args.args + fn.args.kwonlyargs} - {"self", "cls"}
            used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
            returns = [n.value for n in ast.walk(fn) if isinstance(n, ast.Return) and n.value is not None]
            literal = returns and all(isinstance(r, ast.Dict) and all(isinstance(v, ast.Constant) for v in r.values) for r in returns)
            if literal and args and not args & used:
                offenders.append(f"{path.name}:{fn.name}")
    assert offenders == []


def test_pathway_enrichment_is_a_real_test():
    significant = PathwayEnrichmentEngine.enrich_variants(["BRCA1", "BRCA2", "RAD51"])["enriched_pathways"][0]
    assert significant["p_value"] < 1e-6
    assert significant["fold_enrichment"] > 100
    assert "get_pathway_hierarchy" not in dir(PathwayEnrichmentEngine)
    one_gene = PathwayEnrichmentEngine.enrich_variants(["BRCA1"])["enriched_pathways"][0]
    assert one_gene["p_value"] > significant["p_value"]
    assert 0.0 <= PathwayEnrichmentEngine.compute_pathway_impact_score([significant]) <= 1.0


def test_missing_labs_are_not_treated_as_normal():
    case = {"id": "x", "cancer_type": "NSCLC", "variants": ["EGFR L858R"], "labs": {"eGFR": 80.0}}
    decision = PersephoneKernel().execute_case(case).governance_state
    assert decision["status"] == "ABSTAIN"
    assert decision["abstention_reason"] == "INSUFFICIENT_EVIDENCE"
    assert set(decision["safety_assessment"]["not_assessed"]) == {"AST_ALT_xULN", "ANC", "platelets", "QTc"}
    assert decision["confidence"] is None


def test_case_contract_invents_nothing():
    case = CaseSchemaValidator.validate_case_input({"patient": {"id": "x"}})
    patient = case["patient"]
    assert patient["name"] is None and patient["hrd_score"] is None and patient["labs"] == {} and patient["variants"] == []
    assert case["drug"] is None and case["imaging"] == {} and case["monitoring"] == {}
    with pytest.raises(ValueError):
        CaseSchemaValidator.validate_case_input({})


def test_organ_rules_report_what_was_not_measured():
    rules = ClinicalRulesEvaluator.evaluate_organ_clearances({})
    assert rules["status"] == "NOT_ASSESSED" and not rules["passed_safety_thresholds"]
    assert "eGFR" in rules["not_assessed"] and "ANC" in rules["not_assessed"]


def test_safety_agent_uses_the_patients_labs():
    def audit(labs, drug="Olaparib"):
        board = BlackboardMemory()
        board.write("patient_twin", {"id": "x", "labs": labs})
        board.write("DRUG_SENSITIVITY_SCORES", [{"drug": drug}] if drug else [])
        agent = SafetyAgent()
        agent.run_lifecycle(board)
        return board.read("safety_audits")[0]["status"]
    assert audit({}) == "NOT_ASSESSED"
    healthy = {"eGFR": 80, "AST_ALT_xULN": 1, "bilirubin_xULN": 1, "ANC": 2000, "platelets": 200000, "QTc": 420}
    assert audit(healthy) == "APPROVED"
    assert audit({**healthy, "eGFR": 12}) == "BLOCKED"
    assert audit(healthy, drug=None) == "NO_DRUG"


def test_timeline_holds_only_recorded_events():
    assert PatientTimeline.get_patient_timeline("anyone") == []
    state = ClinicalMonitor.evaluate_patient_state("anyone")
    assert state["status"] == "NO_RECORD" and state["alerts"] == []
    assert state["summaryMetrics"]["currentVolume"] is None


def test_genomics_does_not_invent_measurements():
    result = GenomicsRegistry.run_genomic_pipeline({"genes": ["KRAS"]})
    assert result["tmb"] is None and result["msi"] is None and result["mutation_signature"] is None
    assert all(v.get("hgvsc") == "c.unknown" for v in result["annotated_variants"] if "hgvsc" in v)


def test_safety_rules_read_labs_alongside_other_clinical_metrics():
    from backend.python.compute.governance.registry import GovernanceRegistry
    patient = {
        "id": "x",
        "clinicalMetrics": {"renal": "", "hepatic": ""},
        "labs": {"eGFR": 12, "AST_ALT_xULN": 1, "bilirubin_xULN": 0.8, "ANC": 2400, "platelets": 210000, "QTc": 420},
    }
    rules = GovernanceRegistry.evaluate_safety(patient, "Olaparib")["clinical_rules"]
    assert rules["evaluated_metrics"]["eGFR"] == 12
    assert rules["critical_violations_count"] >= 1
