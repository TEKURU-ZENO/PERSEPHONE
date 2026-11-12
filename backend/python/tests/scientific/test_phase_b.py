"""
backend/python/tests/scientific/test_phase_b.py

Phase B is off by default because its one test did not clear the preregistered bar. These tests keep its code
correct for when it is turned on with PERSEPHONE_PHASE_B=1, and check that it really is off otherwise.
"""

import pytest

from backend.python.compute.clinical_evidence.drug_normalizer import unrecognised_drug_names
from backend.python.compute.clinical_evidence.schemas import PatientClinicalProfile
from backend.python.compute.evidence_rag import retrieval
from backend.python.compute.evidence_rag.pipeline import EvidencePipeline, system_prompt
from backend.python.compute.evidence_rag.retrieval import build_plan, disease_of, matches_disease
from backend.python.compute.evidence_rag.schemas import SUPPORTS, GroundedAnswer, GroundedClaim, Passage
from backend.python.compute.evidence_rag.verification import resolve_evidence_id


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("PERSEPHONE_PHASE_B", "1")


def passage(disease, therapy="Vorasidenib", text="IDH1 R132H glioma. Therapy: Vorasidenib. Vorasidenib improved progression-free survival in this fictional study."):
    return Passage(evidence_id="CIVIC:EID9", source="civic", title="Fictional", text=text, url="https://example.org",
                   tier=1, stance=SUPPORTS, disease=disease, therapies=[therapy])


def plan(cancer, mutation="IDH1 R132H"):
    return build_plan(PatientClinicalProfile(patient_id="T", cancer_type=cancer, stage="Stage II", somatic_mutations=[mutation]), None)


def test_phase_b_is_off_by_default(monkeypatch):
    monkeypatch.delenv("PERSEPHONE_PHASE_B", raising=False)
    assert not retrieval.phase_b()
    assert disease_of("Oligodendroglioma")[0] == "Oligodendroglioma"


def test_glioma_subtypes_and_mds_names_are_matched(on):
    assert disease_of("Oligodendroglioma")[0] == "glioma"
    assert matches_disease(passage("Low Grade Glioma"), plan("Oligodendroglioma"))
    assert disease_of("Myelodysplasia")[0] == disease_of("Myelodysplastic Syndromes")[0] == "myelodysplastic syndrome"


def test_tumor_agnostic_evidence_applies_to_solid_tumors_only(on):
    assert matches_disease(passage("Solid Tumor"), plan("Pancreatic cancer"))
    assert not matches_disease(passage("Solid Tumor"), plan("acute myeloid leukemia"))


def test_ids_written_with_the_block_label_are_found(on):
    table = {"CIVIC:EID9": passage("Glioma")}
    assert resolve_evidence_id("EVIDENCE [CIVIC:EID9]", table) == "CIVIC:EID9"


def test_newer_drug_stems_are_recognised_without_phase_b(monkeypatch):
    monkeypatch.delenv("PERSEPHONE_PHASE_B", raising=False)
    text = "tazemetostat, vorasidenib, revumenib, asciminib, vandetanib, everolimus and camizestrant"
    assert unrecognised_drug_names(text) == ["asciminib", "camizestrant", "everolimus", "revumenib", "tazemetostat", "vandetanib", "vorasidenib"]
    assert unrecognised_drug_names("the patient was seen in clinic and given a pen nib") == []


def test_the_prompt_says_resistance_applies_to_the_named_drug(on, monkeypatch):
    assert "applies to the drug named in that block" in system_prompt()
    monkeypatch.setenv("PERSEPHONE_PHASE_B", "0")
    assert "applies to the drug named in that block" not in system_prompt()


class Sources:
    def civic(self, term, gene_level=False):
        return [passage("Low Grade Glioma")]

    def moalmanac(self, gene, alteration):
        return []

    def fda_label(self, drug):
        return None

    def pubmed(self, query, retmax=12):
        return []

    def trials(self, condition, term, page_size=5):
        return []


def test_an_abstention_despite_curated_support_is_asked_once_more(on):
    answers = [GroundedAnswer(abstain=True, abstain_reason="Not sure."),
               GroundedAnswer(recommendation="Vorasidenib", claims=[GroundedClaim(
                   statement="Vorasidenib improved progression-free survival.", evidence_ids=["CIVIC:EID9"],
                   quote="Vorasidenib improved progression-free survival in this fictional study")])]
    prompts = []

    def generate(system, prompt):
        prompts.append(prompt)
        return answers[len(prompts) - 1]

    profile = PatientClinicalProfile(patient_id="T", cancer_type="Oligodendroglioma", stage="Stage II", somatic_mutations=["IDH1 R132H"])
    result = EvidencePipeline(sources=Sources(), generate=generate, provider="fake", model="fake").run(profile)
    assert len(prompts) == 2 and "You abstained" in prompts[1] and "Vorasidenib" in prompts[1]
    assert result.status == "RECOMMENDED"
