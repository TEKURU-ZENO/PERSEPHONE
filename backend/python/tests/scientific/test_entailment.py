"""
backend/python/tests/scientific/test_entailment.py

The support check: a claim its source contradicts fails, weak support needs sign-off, and a missing model is
reported rather than passed silently. A stand-in replaces the model, so these tests need no download.
"""

from unittest import mock

import pytest

from backend.python.compute.evidence_rag import entailment
from backend.python.compute.evidence_rag.retrieval import build_plan
from backend.python.compute.evidence_rag.schemas import GroundedClaim, Passage
from backend.python.compute.evidence_rag.verification import check_claim, check_support
from backend.python.compute.clinical_evidence.schemas import PatientClinicalProfile

TEXT = ("Olaparib maintenance improved overall survival in BRCA-mutated ovarian cancer. "
        "The improvement was clinically meaningful but not statistically significant.")
PASSAGE = Passage(evidence_id="PMID:11111111", source="pubmed", title="Fictional trial", text=TEXT, url="https://example.org",
                  pmid="11111111", tier=1, disease="ovarian cancer", therapies=["Olaparib"])


def plan():
    return build_plan(PatientClinicalProfile(patient_id="T", cancer_type="Ovarian Cancer", stage="Stage III", somatic_mutations=["BRCA1 mutation"]), None)


def claim(statement):
    return GroundedClaim(statement=statement, evidence_ids=["PMID:11111111"], quote="Olaparib maintenance improved overall survival")


def scored(entail, contradict):
    return mock.patch.object(entailment, "scores", return_value=[(entail, contradict)])


def test_a_claim_copied_from_its_source_needs_no_model():
    with mock.patch.object(entailment, "scores", side_effect=AssertionError("model should not run")):
        assert check_support("Olaparib maintenance improved overall survival in BRCA-mutated ovarian cancer", [PASSAGE])[0] == "verbatim"


def test_a_contradicted_claim_fails():
    with scored(0.01, 0.99):
        result = check_claim(claim("Olaparib showed a statistically significant overall survival improvement in ovarian cancer."), {PASSAGE.evidence_id: PASSAGE}, plan())
    assert not result.verified and result.support == "contradicted"
    assert any("opposite" in p for p in result.problems)


def test_weak_support_passes_but_is_marked():
    with scored(0.2, 0.3):
        result = check_claim(claim("Olaparib maintenance helped patients with ovarian cancer live longer."), {PASSAGE.evidence_id: PASSAGE}, plan())
    assert result.verified and result.support == "weak" and result.entailment == 0.2


@pytest.mark.parametrize("contradiction, support", [(0.89, "supported"), (0.9, "contradicted")])
def test_the_contradiction_threshold(contradiction, support):
    with scored(0.6, contradiction):
        assert check_support("Olaparib maintenance helped patients live longer.", [PASSAGE])[0] == support


def test_a_missing_model_is_reported_not_passed_as_checked():
    with mock.patch.object(entailment, "scores", side_effect=entailment.EntailmentUnavailable("not cached")):
        assert check_support("Olaparib maintenance helped patients live longer.", [PASSAGE]) == ("not_checked", None, None)


def test_the_check_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("PERSEPHONE_ENTAILMENT", "0")
    with mock.patch.object(entailment, "scores", side_effect=AssertionError("model should not run")):
        assert check_support("Olaparib maintenance helped patients live longer.", [PASSAGE])[0] == "not_checked"

