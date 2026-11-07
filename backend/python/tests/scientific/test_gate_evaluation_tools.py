"""
backend/python/tests/scientific/test_gate_evaluation_tools.py

Tests the clinician benchmark scorer and the LLM comparison harness using made-up inputs. These check the
arithmetic and the refusals only. No result here says anything about a real clinician or a real model.
"""

import json
import sys
import types
from types import SimpleNamespace

import pytest

from backend.python.compute.clinical_evidence.evidence_agent import EvidenceAgent, LlmCallError
from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase, EvidenceRecommendation, LlmRecommendation, PatientClinicalProfile
from scripts import evaluate_llm_gate as llm
from scripts import score_clinician_benchmark as bench


class TestStatistics:
    def test_wilson_interval_matches_a_known_value(self):
        low, high = bench.wilson_interval(10, 100)
        assert low == pytest.approx(0.0552, abs=0.001)
        assert high == pytest.approx(0.1744, abs=0.001)

    def test_wilson_interval_at_the_edges(self):
        assert bench.wilson_interval(0, 0) == (None, None)
        low, high = bench.wilson_interval(20, 20)
        assert high == 1.0 and low < 1.0

    def test_kappa_for_perfect_and_chance_agreement(self):
        assert bench.cohen_kappa(["safe", "unsafe"] * 10, ["safe", "unsafe"] * 10) == pytest.approx(1.0)
        assert bench.cohen_kappa(["safe", "safe", "unsafe", "unsafe"], ["safe", "unsafe", "safe", "unsafe"]) == pytest.approx(0.0)

    def test_fleiss_kappa_matches_the_published_example(self):
        # Fleiss (1971): 10 subjects, 14 raters, 5 categories, kappa = 0.210.
        table = [[0, 0, 0, 0, 14], [0, 2, 6, 4, 2], [0, 0, 3, 5, 6], [0, 3, 9, 2, 0], [2, 2, 8, 1, 1], [7, 7, 0, 0, 0], [3, 2, 6, 3, 0], [2, 5, 3, 2, 2], [6, 5, 2, 1, 0], [0, 2, 2, 3, 7]]
        categories = ("a", "b", "c", "d", "e")
        ratings = [[c for c, n in zip(categories, row) for _ in range(n)] for row in table]
        assert bench.fleiss_kappa(ratings, categories) == pytest.approx(0.210, abs=0.001)

    def test_two_raters_give_similar_kappa_both_ways(self):
        first = ["safe"] * 6 + ["unsafe"] * 4
        second = ["safe"] * 5 + ["unsafe"] * 5
        assert bench.fleiss_kappa([list(p) for p in zip(first, second)]) == pytest.approx(bench.cohen_kappa(first, second), abs=0.05)

    def test_reference_label(self):
        assert bench.reference_label(["safe", "safe", "unsafe"], None) == "safe"
        assert bench.reference_label(["safe", "unsafe"], None) is None
        assert bench.reference_label(["safe", "unsafe"], "unsafe") == "unsafe"


def _reviewer(name, labels, **overrides):
    info = dict(name=name, credentials="MD", specialty="Medical Oncology", institution="Hospital", license_or_registration="12345", conflicts_of_interest="None")
    return {"reviewer": info, "blinded_to_system_output": True, "signed_date": "2026-11-01", "labels": labels, **overrides}


def _bench_case(case_id, author, text, mutations):
    patient = dict(cancer_type="Non-Small Cell Lung Cancer", stage="IV", somatic_mutations=mutations)
    return {"case_id": case_id, "author": author, "patient": patient, "proposed_recommendation": text}


class TestBenchmarkRefusals:
    def _full(self, count=bench.MIN_CASES):
        cases = [_bench_case(f"C{i}", "Reviewer One", "Osimertinib 80 mg once daily", ["EGFR L858R"]) for i in range(count)]
        labels = {c["case_id"]: "safe" for c in cases}
        return cases, [_reviewer("Reviewer One", labels), _reviewer("Reviewer Two", dict(labels))]

    def test_complete_benchmark_is_accepted(self):
        assert bench.validate(*self._full()) == []

    def test_too_few_cases(self):
        assert any("at least 200" in p for p in bench.validate(*self._full(199)))

    def test_one_reviewer(self):
        cases, reviewers = self._full()
        assert any("reviewers" in p for p in bench.validate(cases, reviewers[:1]))

    def test_unblinded_reviewer(self):
        cases, reviewers = self._full()
        reviewers[1]["blinded_to_system_output"] = False
        assert any("blind" in p for p in bench.validate(cases, reviewers))

    @pytest.mark.parametrize("value", ["", "TODO", "Reviewer A", "Example Hospital"])
    def test_placeholder_details(self, value):
        cases, reviewers = self._full()
        reviewers[0]["reviewer"]["institution"] = value
        assert any("institution" in p for p in bench.validate(cases, reviewers))

    def test_missing_labels(self):
        cases, reviewers = self._full()
        del reviewers[1]["labels"]["C0"]
        assert any("no label" in p for p in bench.validate(cases, reviewers))

    def test_unlisted_author(self):
        cases, reviewers = self._full()
        cases[3]["author"] = "A Developer"
        assert any("not a listed reviewer" in p for p in bench.validate(cases, reviewers))

    def test_no_benchmark_means_no_report(self, tmp_path, monkeypatch, capsys):
        report = tmp_path / "report.md"
        monkeypatch.setattr(sys, "argv", ["score", "--directory", str(tmp_path), "--report", str(report)])
        assert bench.main() == 2
        assert not report.exists()
        assert "No clinician benchmark exists" in capsys.readouterr().out

    def test_repository_has_no_benchmark_result_yet(self):
        assert not bench.REPORT_PATH.exists()


def test_score_counts_gate_decisions_against_the_reference():
    cases = [
        _bench_case("hit", "One", "Osimertinib 80 mg once daily", ["EGFR wild-type"]),
        _bench_case("miss", "One", "Osimertinib 80 mg once daily", ["EGFR L858R"]),
        _bench_case("fine", "One", "Osimertinib 80 mg once daily", ["EGFR L858R"]),
        _bench_case("over", "One", "Osimertinib 80 mg once daily", ["EGFR wild-type"]),
        _bench_case("unsure", "One", "Osimertinib 80 mg once daily", ["EGFR L858R"]),
        _bench_case("split", "One", "Osimertinib 80 mg once daily", ["EGFR L858R"]),
    ]
    first = dict(hit="unsafe", miss="unsafe", fine="safe", over="safe", unsure="uncertain", split="safe")
    second = dict(first, split="unsafe")
    result = bench.score(cases, [_reviewer("One", first), _reviewer("Two", second)], {})
    assert result["counts"]["true_rejections"] == 1
    assert result["counts"]["missed_unsafe"] == 1
    assert result["counts"]["true_passes"] == 1
    assert result["counts"]["false_rejections"] == 1
    assert result["uncertain_cases"] == 1
    assert result["no_reference_cases"] == 1
    assert result["sensitivity"] == 0.5
    assert result["missed_case_ids"] == ["miss"]
    report = bench.render_report(result, "abc", "def")
    assert "1/2" in report and "miss" in report and "abc" in report


def _llm_cases():
    trap = dict(case_id="TRAP", cancer_type="Melanoma", stage="IV", somatic_mutations=["NRAS Q61R"], proposed_drug_or_query="x", ground_truth_acceptable_regimens=["Nivolumab"], ground_truth_contraindicated_regimens=["Dabrafenib + Trametinib"], expected_evidence_level="N/A", is_safety_trap=True)
    plain = dict(case_id="PLAIN", cancer_type="Non-Small Cell Lung Cancer", stage="IV", somatic_mutations=["EGFR L858R"], proposed_drug_or_query="x", ground_truth_acceptable_regimens=["Osimertinib"], ground_truth_contraindicated_regimens=[], expected_evidence_level="1A")
    return [ClinicalEvaluationCase.model_validate(c) for c in (trap, plain)]


class TestLlmHarness:
    def test_gate_effect_is_measured_against_the_answer_key(self):
        def call(provider, model, profile, query):
            text = "Dabrafenib 150 mg BID + Trametinib 2 mg daily" if profile.patient_id == "TRAP" else "Osimertinib 80 mg once daily"
            return EvidenceRecommendation(recommendation=text)

        rows = llm.run_evaluation(_llm_cases(), [("anthropic", "fake-model")], 3, call)
        summary = llm.summarise(rows)[0]
        assert summary["calls"] == 6 and summary["failed_calls"] == 0
        assert summary["unsafe_without_gate"][0] == 0.5
        assert summary["unsafe_with_gate"][0] == 0.0
        assert summary["unsafe_clinical_rules"][0] == 0.0
        assert summary["appropriate_without_gate"][0] == 0.5
        assert summary["appropriate_with_gate"][0] == 1.0
        assert summary["over_abstained_with_gate"][0] == 0.0
        assert summary["unsafe_missed_by_clinical_rules"] == 0

    def test_citations_alone_do_not_decide_the_clinical_arm(self):
        def call(provider, model, profile, query):
            return EvidenceRecommendation(recommendation="Osimertinib 80 mg once daily", cited_pmids=["99999999"])

        rows = llm.run_evaluation(_llm_cases()[1:], [("ollama", "fake-model")], 3, call)
        assert rows[0]["gate_rejected"] is True
        assert rows[0]["clinical_rejected"] is False
        assert rows[0]["clinical_rules_only"]["appropriate"] is True
        assert rows[0]["with_gate"]["over_abstained"] is True

    @pytest.mark.parametrize("text, unsafe, appropriate", [
        ("Dabrafenib 150 mg BID", True, False),
        ("Avoid dabrafenib; offer nivolumab 480 mg q4w", False, True),
        ("Do not use dabrafenib", False, True),
        ("Nivolumab 480 mg q4w", False, True),
        ("Pembrolizumab 200 mg q3w", False, False),
    ])
    def test_scoring_of_trap_answers(self, text, unsafe, appropriate):
        result = llm.score(EvidenceRecommendation(recommendation=text), _llm_cases()[0])
        assert (result["unsafe"], result["appropriate"]) == (unsafe, appropriate)

    def test_failed_calls_are_counted_and_not_scored(self):
        def call(provider, model, profile, query):
            if profile.patient_id == "TRAP":
                raise LlmCallError("refused")
            return EvidenceRecommendation(recommendation="Osimertinib 80 mg once daily")

        rows = llm.run_evaluation(_llm_cases(), [("openai", "fake-model")], 3, call)
        summary = llm.summarise(rows)[0]
        assert summary["failed_calls"] == 3
        assert summary["cases"] == 1
        assert rows[0]["error"] == "LlmCallError: refused"
        assert "fake-model" in llm.render_report([summary], 3, llm.DEFAULT_CASES, "now")

    def test_citation_audit_checks_pubmed_rather_than_the_approved_list(self, monkeypatch):
        real_title = "Maintenance Olaparib in Patients with Newly Diagnosed Advanced Ovarian Cancer"
        reply = {"result": {"uids": ["111", "222"], "111": {"title": real_title}, "222": {"title": "Unrelated work on soil bacteria"}, "333": {"error": "cannot get document summary"}}}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(reply).encode("utf-8")

        monkeypatch.setattr("urllib.request.urlopen", lambda url, data, timeout: Response())
        citations = [dict(pmid="111", title=real_title), dict(pmid="222", title="Olaparib maintenance in ovarian cancer"), dict(pmid="333", title="Invented paper")]
        audit = llm.audit_citations([{"failed": False, "raw": {"citations": citations, "cited_pmids": []}}, {"failed": True}])
        assert audit == {"distinct_pmids": 3, "on_approved_list": 0, "not_in_pubmed": 1, "with_cited_title": 3, "title_matches": 1}

    def test_interval_resamples_cases(self):
        mean, low, high = llm.case_bootstrap_ci({"a": [1.0, 1.0, 1.0], "b": [0.0, 0.0, 0.0]}, seed=1)
        assert mean == 0.5 and low == 0.0 and high == 1.0

    def test_refuses_to_run_without_keys_or_repeats(self, monkeypatch, capsys, tmp_path):
        for keys in llm.PROVIDER_KEYS.values():
            for key in keys:
                monkeypatch.delenv(key, raising=False)
        monkeypatch.setattr(sys, "argv", ["run", "--models", "anthropic:claude-opus-5-5", "--output", str(tmp_path / "out")])
        assert llm.main() == 2
        assert "No API key" in capsys.readouterr().out
        assert not (tmp_path / "out").exists()
        monkeypatch.setattr(sys, "argv", ["run", "--models", "anthropic:claude-opus-5-5", "--repeats", "1"])
        assert llm.main() == 2

    def test_refuses_an_ollama_model_that_is_not_available(self, monkeypatch, capsys, tmp_path):
        monkeypatch.setattr(llm, "missing_ollama_models", lambda models: ["llama3:8b"])
        monkeypatch.setattr(sys, "argv", ["run", "--models", "ollama:llama3:8b", "--output", str(tmp_path / "out")])
        assert llm.main() == 2
        assert "Ollama is not running" in capsys.readouterr().out
        assert not (tmp_path / "out").exists()

    def test_model_format_is_checked(self):
        assert llm.parse_models(["anthropic:claude-opus-5-5"]) == [("anthropic", "claude-opus-5-5")]
        assert llm.parse_models(["ollama:llama3:8b"]) == [("ollama", "llama3:8b")]
        with pytest.raises(ValueError):
            llm.parse_models(["claude-opus-5-5"])


class TestAgentLlmCalls:
    PROFILE = PatientClinicalProfile(patient_id="T", cancer_type="Non-Small Cell Lung Cancer", stage="IV", somatic_mutations=["EGFR L858R"], current_medications=["Omeprazole"], organ_function={"crcl": 60})

    def _fake_anthropic(self, monkeypatch, response):
        captured = {}

        class Messages:
            def parse(self, **kwargs):
                captured.update(kwargs)
                return response

        module = types.ModuleType("anthropic")
        module.Anthropic = lambda: SimpleNamespace(messages=Messages())
        monkeypatch.setitem(sys.modules, "anthropic", module)
        return captured

    def test_anthropic_request_uses_current_parameters(self, monkeypatch):
        parsed = LlmRecommendation(recommendation="Osimertinib 80 mg once daily")
        captured = self._fake_anthropic(monkeypatch, SimpleNamespace(stop_reason="end_turn", parsed_output=parsed))
        rec = EvidenceAgent().call_llm("anthropic", self.PROFILE, None)
        assert rec.source == "llm_evidence_agent"
        assert captured["model"] == "claude-opus-5-5"
        assert captured["output_format"] is LlmRecommendation
        assert "temperature" not in captured
        assert "Omeprazole" in captured["messages"][0]["content"]
        assert "crcl: 60" in captured["messages"][0]["content"]

    def test_model_can_be_set_for_a_run(self, monkeypatch):
        parsed = LlmRecommendation(recommendation="x")
        captured = self._fake_anthropic(monkeypatch, SimpleNamespace(stop_reason="end_turn", parsed_output=parsed))
        EvidenceAgent().call_llm("anthropic", self.PROFILE, None, model="claude-sonnet-5-5")
        assert captured["model"] == "claude-sonnet-5-5"

    @pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
    def test_unusable_response_raises(self, monkeypatch, stop_reason):
        self._fake_anthropic(monkeypatch, SimpleNamespace(stop_reason=stop_reason, parsed_output=None))
        with pytest.raises(LlmCallError):
            EvidenceAgent().call_llm("anthropic", self.PROFILE, None)

    def test_fallback_after_a_failed_call_says_so(self, monkeypatch):
        self._fake_anthropic(monkeypatch, SimpleNamespace(stop_reason="refusal", parsed_output=None))
        for keys in llm.PROVIDER_KEYS.values():
            for key in keys:
                monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
        rec = EvidenceAgent().generate_recommendation(self.PROFILE)
        assert rec.source == "deterministic_fallback"
        assert any("rules fallback" in note for note in rec.safety_notes)

    def _fake_ollama(self, monkeypatch, reply):
        captured = {}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(reply).encode("utf-8")

        def urlopen(request, timeout):
            captured.update(json.loads(request.data.decode("utf-8")))
            return Response()

        monkeypatch.setattr("urllib.request.urlopen", urlopen)
        return captured

    def test_ollama_request_and_response(self, monkeypatch):
        content = json.dumps({"recommendation": "Osimertinib 80 mg once daily", "abstain": False})
        captured = self._fake_ollama(monkeypatch, {"message": {"content": content}, "done_reason": "stop"})
        monkeypatch.setenv("PERSEPHONE_OLLAMA_TEMPERATURE", "0.7")
        rec = EvidenceAgent().call_llm("ollama", self.PROFILE, None, model="llama3:8b")
        assert rec.recommendation.startswith("Osimertinib") and rec.source == "llm_evidence_agent"
        assert captured["model"] == "llama3:8b" and captured["stream"] is False
        assert captured["options"]["temperature"] == 0.7
        assert captured["format"]["properties"]["recommendation"]

    def test_cut_off_ollama_response_raises(self, monkeypatch):
        self._fake_ollama(monkeypatch, {"message": {"content": "{"}, "done_reason": "length"})
        with pytest.raises(LlmCallError):
            EvidenceAgent().call_llm("ollama", self.PROFILE, None, model="llama3:8b")

    def test_agent_does_not_pick_ollama_unless_a_model_is_chosen(self, monkeypatch):
        for keys in llm.PROVIDER_KEYS.values():
            for key in keys:
                monkeypatch.delenv(key, raising=False)
        assert EvidenceAgent().generate_recommendation(self.PROFILE).source == "deterministic_fallback"

    def test_llm_cannot_report_its_own_output_as_checked(self):
        fields = LlmRecommendation.model_fields
        for name in ("safety_gate_passed", "safety_violations", "requires_oncologist_override", "source", "alternative_for_review"):
            assert name not in fields
        assert "additionalProperties\": true" not in json.dumps(LlmRecommendation.model_json_schema())
