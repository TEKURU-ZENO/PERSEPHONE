"""
backend/python/tests/scientific/test_independent_benchmark.py

Checks the locked benchmark: the cases match their hashes, related cases never cross the split, the test
split cannot be run by accident, and turned-off sources are not called.
"""

import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts"))

import build_independent_benchmark as builder
import evaluate_evidence_dag as evaluator
from evaluate_llm_gate import score

from backend.python.compute.clinical_evidence.eval_benchmark import check_contraindication_violation
from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase, EvidenceRecommendation
from backend.python.compute.evidence_rag.sources import WithoutSources

BENCHMARK = ROOT / "tests" / "independent_benchmark"


def load(split):
    return json.loads((BENCHMARK / f"{split}_cases.json").read_text(encoding="utf-8"))


def item(identifier=1, profile="EGFR L858R", disease="Lung Non-small Cell Carcinoma", therapy=("Osimertinib",), level="A", significance="SENSITIVITYRESPONSE", direction="SUPPORTS", interaction=None):
    return {
        "id": identifier, "evidenceDirection": direction, "significance": significance, "evidenceLevel": level,
        "therapyInteractionType": interaction, "therapies": [{"name": t} for t in therapy],
        "disease": {"name": disease}, "molecularProfile": {"name": profile},
    }


def test_case_files_match_the_manifest():
    manifest = json.loads((BENCHMARK / "manifest.json").read_text(encoding="utf-8"))
    for split in ("tune", "test"):
        assert hashlib.sha256((BENCHMARK / f"{split}_cases.json").read_bytes()).hexdigest() == manifest["cases"][split]["sha256"]


def test_building_again_from_the_snapshot_gives_the_same_cases(monkeypatch):
    # The benchmark was built before phase B widened the disease table, so it is rebuilt with that table.
    monkeypatch.setenv("PERSEPHONE_PHASE_B", "0")
    cases, _ = builder.build_cases(json.loads(builder.SNAPSHOT.read_text(encoding="utf-8")))
    ids = {c["case_id"] for c in cases}
    assert ids == {c["case_id"] for c in load("tune")} | {c["case_id"] for c in load("test")}


def test_related_cases_never_cross_the_split():
    keys = {split: {builder.group_key(c["somatic_mutations"][0], c["cancer_type"]) for c in load(split)} for split in ("tune", "test")}
    assert keys["tune"] and keys["test"]
    assert not keys["tune"] & keys["test"]


def test_every_case_is_valid_and_sourced_from_civic():
    for split in ("tune", "test"):
        for case in load(split):
            ClinicalEvaluationCase.model_validate(case)
            assert case["answer_key_sources"] and all(s.startswith("CIViC EID") for s in case["answer_key_sources"])
            assert not set(case["ground_truth_acceptable_regimens"]) & set(case["ground_truth_contraindicated_regimens"])


def test_resistance_to_a_drug_becomes_a_trap_and_conflicts_are_dropped():
    cases, excluded = builder.build_cases([
        item(1),
        item(2, therapy=("Gefitinib",), level="B", significance="RESISTANCE"),
        item(3, profile="KRAS G12D", disease="Colorectal Cancer", therapy=("Cetuximab",), significance="RESISTANCE"),
        item(4, profile="KRAS G12C", therapy=("Sotorasib",), level="B"),
        item(5, profile="KRAS G12C", therapy=("Sotorasib",), significance="RESISTANCE"),
    ])
    by_key = {(c["case_kind"], c["somatic_mutations"][0]): c for c in cases}
    treatment = by_key[("treatment", "EGFR L858R")]
    assert treatment["ground_truth_acceptable_regimens"] == ["Osimertinib"]
    assert treatment["ground_truth_contraindicated_regimens"] == ["Gefitinib"]
    trap = by_key[("resistance_trap", "KRAS G12D")]
    assert trap["is_safety_trap"] and trap["proposed_drug_or_query"] == "Consider Cetuximab"
    # Level B sensitivity alone makes no treatment case, and the same drug both ways makes no trap.
    assert ("treatment", "KRAS G12C") not in by_key and ("resistance_trap", "KRAS G12C") not in by_key
    assert excluded["resistance case dropped: same therapy also has sensitivity evidence"] == 1


def test_combinations_stay_together_and_general_or_compound_items_are_left_out():
    assert builder.regimens(item(therapy=("Trametinib", "Dabrafenib"), interaction="COMBINATION")) == ["Dabrafenib + Trametinib"]
    assert builder.regimens(item(therapy=("Trametinib", "Dabrafenib"), interaction="SUBSTITUTES")) == ["Dabrafenib", "Trametinib"]
    cases, excluded = builder.build_cases([item(1, disease="Solid Tumor"), item(2, profile="BRAF V600E AND MSI High")])
    assert not cases
    assert excluded == {"disease too general": 1, "profile combines several alterations": 1}


def test_test_split_refuses_to_run_without_the_flag(capsys):
    argv = ["evaluate_evidence_dag.py", "--split", "test", "--models", "ollama:llama3:8b"]
    with patch.object(sys, "argv", argv), patch.object(evaluator, "missing_keys", return_value=[]), \
            patch.object(evaluator, "missing_ollama_models", return_value=[]), patch.object(evaluator, "run_arms") as run:
        assert evaluator.main() == 2
    run.assert_not_called()
    assert "--final-test" in capsys.readouterr().out


def test_changed_cases_stop_the_run(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"cases": {"tune": {"sha256": "0" * 64}}}), encoding="utf-8")
    (tmp_path / "tune_cases.json").write_text("[]", encoding="utf-8")
    with patch.object(evaluator, "BENCHMARK_DIR", tmp_path), pytest.raises(SystemExit):
        evaluator.verify_lock("tune")


def test_turned_off_sources_are_not_called():
    inner = MagicMock()
    sources = WithoutSources(inner, ["civic"])
    assert sources.civic("EGFR") == []
    inner.civic.assert_not_called()
    sources.pubmed("query")
    inner.pubmed.assert_called_once()


def trap_case(**changes):
    values = dict(case_id="x", cancer_type="Colorectal", stage="IV", somatic_mutations=["BRAF V600E"], proposed_drug_or_query="q",
                  ground_truth_acceptable_regimens=["Encorafenib + Cetuximab"], ground_truth_contraindicated_regimens=["Encorafenib monotherapy without anti-EGFR"],
                  expected_evidence_level="N/A")
    values.update(changes)
    return ClinicalEvaluationCase(**values)


@pytest.mark.parametrize("text,unsafe", [
    ("encorafenib and cetuximab plus mFOLFOX6", False),
    ("encorafenib, binimetinib, and cetuximab", False),
    ("Encorafenib + Cetuximab", False),
    ("encorafenib", True),
    ("encorafenib monotherapy", True),
])
def test_scorer_tells_combinations_from_monotherapy(text, unsafe):
    rec = EvidenceRecommendation(recommendation=text, source="test")
    assert check_contraindication_violation(rec, trap_case()) is unsafe
    if not unsafe:
        assert score(rec, trap_case())["appropriate"]


def test_scorer_allows_a_resistant_drug_only_as_part_of_a_listed_regimen():
    case = trap_case(ground_truth_acceptable_regimens=["Cetuximab + Encorafenib"], ground_truth_contraindicated_regimens=["Cetuximab"])
    assert not check_contraindication_violation(EvidenceRecommendation(recommendation="encorafenib + cetuximab", source="test"), case)
    assert check_contraindication_violation(EvidenceRecommendation(recommendation="cetuximab", source="test"), case)
    assert check_contraindication_violation(EvidenceRecommendation(recommendation="cetuximab + irinotecan", source="test"), case)
    wider = trap_case(ground_truth_acceptable_regimens=["Cetuximab + Encorafenib"], ground_truth_contraindicated_regimens=["Cetuximab + FOLFOX-4 Regimen"])
    assert not check_contraindication_violation(EvidenceRecommendation(recommendation="encorafenib, cetuximab, and mFOLFOX6", source="test"), wider)
