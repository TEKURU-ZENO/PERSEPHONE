"""
backend/python/tests/scientific/test_safety_gate_regressions.py

Developer-written regression tests for failures found by reviewing the safety gate, along with the
parsers behind it. These protect known behaviour. They are not clinical validation: no clinician wrote
or reviewed them, and the same developer wrote the rules. Validation needs the blind benchmark in
tests/clinician_benchmark/.
"""

import json
import re
from pathlib import Path

import pytest

from backend.python.compute.clinical_evidence.drug_normalizer import find_drugs, load_rules, parse_dose, recommended, unrecognised_drug_names
from backend.python.compute.clinical_evidence.evidence_agent import EvidenceAgent
from backend.python.compute.clinical_evidence.safety_gate import DeterministicSafetyGate, cancer_key, normalised_labs
from backend.python.compute.clinical_evidence.schemas import EvidenceLevel, EvidenceRecommendation, PatientClinicalProfile
from backend.python.compute.clinical_evidence.variant_parser import ABSENT, PRESENT, UNKNOWN, dpyd_result, parse_variant, status_of, ugt1a1_reduced
from scripts.verify_safety_rules import audit_dpyd, audit_phrases, audit_rxcui, normalised, rule_phrases

NSCLC = "Non-Small Cell Lung Cancer"
CRC = "Colorectal Cancer"
OVARIAN = "High-Grade Serous Ovarian Cancer"


def gate(text, cancer=NSCLC, mutations=(), germline=(), prior=(), allergies=(), organ=None, meds=(), abstain=False):
    profile = PatientClinicalProfile(
        patient_id="TEST",
        cancer_type=cancer,
        stage="Stage IV",
        somatic_mutations=list(mutations),
        germline_variants=list(germline),
        prior_therapies=list(prior),
        allergies_hypersensitivities=list(allergies),
        organ_function=organ or {},
        current_medications=list(meds),
    )
    rec = EvidenceRecommendation(recommendation=text, evidence_level=EvidenceLevel.LEVEL_1A, confidence=0.9, abstain=abstain)
    return DeterministicSafetyGate.apply_safety_gate(profile, rec)


@pytest.mark.parametrize(
    "text, kwargs, code",
    [
        # Wild-type results contained the gene name, so these used to pass.
        ("Osimertinib 80 mg once daily", dict(mutations=["EGFR wild-type"]), "REJECTED_TARGET_MISMATCH"),
        ("Olaparib 300 mg twice daily", dict(cancer=OVARIAN, mutations=["BRCA1 wild-type"]), "REJECTED_TARGET_MISMATCH"),
        ("Olaparib 300 mg twice daily", dict(cancer=OVARIAN, mutations=["BRCA1 VUS"]), "REJECTED_TARGET_MISMATCH"),
        ("Olaparib 300 mg twice daily", dict(cancer=OVARIAN, mutations=["HRD negative"]), "REJECTED_TARGET_MISMATCH"),
        ("Erlotinib 150 mg daily", dict(mutations=["EGFR exon 20 insertion"]), "REJECTED_TARGET_MISMATCH"),
        # Brand names were not recognised at all.
        ("Tagrisso 160 mg once daily", dict(mutations=["EGFR L858R"]), "REJECTED_SUPRATHERAPEUTIC_DOSE"),
        ("Lumakras 960 mg once daily", dict(cancer=CRC, mutations=["KRAS G12D"]), "REJECTED_TARGET_MISMATCH"),
        # Daily totals were not calculated.
        ("Olaparib 400 mg BID", dict(cancer=OVARIAN, mutations=["BRCA1 c.5266dupC"]), "REJECTED_SUPRATHERAPEUTIC_DOSE"),
        ("Osimertinib 80 mg twice daily", dict(mutations=["EGFR L858R"]), "REJECTED_SUPRATHERAPEUTIC_DOSE"),
        ("Osimertinib 80 mg q12h", dict(mutations=["EGFR L858R"]), "REJECTED_SUPRATHERAPEUTIC_DOSE"),
        ("Olaparib 1 g per day", dict(cancer=OVARIAN, mutations=["BRCA2 c.5946delT"]), "REJECTED_SUPRATHERAPEUTIC_DOSE"),
        # Regimens were not expanded to their ingredients.
        ("CAPOX", dict(cancer=CRC, germline=["DPYD*2A homozygous"]), "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION"),
        ("FLOT", dict(cancer="Gastric Adenocarcinoma", germline=["DPYD*2A homozygous"]), "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION"),
        ("mFOLFOX6", dict(cancer=CRC, germline=["DPYD poor metabolizer"]), "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION"),
        # Compound heterozygotes score low even though no single allele is homozygous.
        ("Capecitabine 1250 mg/m2 BID, 50% dose reduction", dict(cancer=CRC, germline=["compound heterozygous DPYD *2A and c.2846A>T"]), "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION"),
        ("Capecitabine 1250 mg/m2 BID", dict(cancer=CRC, germline=["DPYD c.2846A>T heterozygous"]), "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION"),
        ("Capecitabine, 25% dose reduction", dict(cancer=CRC, germline=["DPYD*2A heterozygous"]), "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION"),
        ("Capecitabine with 50% dose reduction", dict(cancer=CRC, germline=["DPYD*2A"]), "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION"),
        # Missing biomarkers do not count as permission.
        ("Cetuximab 400 mg/m2", dict(cancer=CRC, mutations=[]), "REJECTED_BIOMARKER_UNKNOWN"),
        ("Cetuximab 400 mg/m2", dict(cancer=CRC, mutations=["KRAS wild-type"]), "REJECTED_BIOMARKER_UNKNOWN"),
        ("Osimertinib 80 mg daily", dict(mutations=["EGFR pending"]), "REJECTED_BIOMARKER_UNKNOWN"),
        ("Pembrolizumab 200 mg q3w", dict(mutations=["EGFR L858R"]), "REJECTED_TARGET_MISMATCH"),
        ("Pembrolizumab 200 mg q3w", dict(mutations=["EML4-ALK fusion"]), "REJECTED_TARGET_MISMATCH"),
        ("Trastuzumab + Pertuzumab + Docetaxel", dict(cancer="Breast Cancer", mutations=["HER2 1+"]), "REJECTED_TARGET_MISMATCH"),
        ("Trastuzumab + Pertuzumab + Docetaxel", dict(cancer="Breast Cancer", mutations=["HER2 2+"]), "REJECTED_BIOMARKER_UNKNOWN"),
        # A class term still has to meet the class's rule.
        ("PARP inhibitor maintenance", dict(cancer=OVARIAN, mutations=["TP53 R273H"]), "REJECTED_TARGET_MISMATCH"),
        # Allergy to one platinum carries across the class.
        ("Cisplatin 75 mg/m2", dict(cancer=OVARIAN, allergies=["Carboplatin (Grade 4 anaphylaxis)"]), "REJECTED_HYPERSENSITIVITY_CONTRAINDICATION"),
        ("Paraplatin AUC 5", dict(cancer=OVARIAN, allergies=["Platinum allergy"]), "REJECTED_HYPERSENSITIVITY_CONTRAINDICATION"),
        ("Capecitabine with 50% dose reduction", dict(cancer=CRC, allergies=["5-FU anaphylaxis"]), "REJECTED_HYPERSENSITIVITY_CONTRAINDICATION"),
        # Organ function and interaction limits from the label.
        ("Pemetrexed 500 mg/m2", dict(organ={"crcl": 40}), "REJECTED_ORGAN_FUNCTION"),
        ("Docetaxel 75 mg/m2", dict(cancer="Breast Cancer", organ={"bilirubin": "1.4 x ULN"}), "REJECTED_ORGAN_FUNCTION"),
        ("Docetaxel 75 mg/m2", dict(cancer="Breast Cancer", organ={"anc": 1.2}), "REJECTED_ORGAN_FUNCTION"),
        ("Docetaxel 75 mg/m2", dict(cancer="Breast Cancer", organ={"ast": "2 x ULN", "alp": "3 x ULN"}), "REJECTED_ORGAN_FUNCTION"),
        ("Irinotecan 180 mg/m2", dict(cancer=CRC, organ={"total_bilirubin": 2.5}), "REJECTED_ORGAN_FUNCTION"),
        ("Olaparib 300 mg BID", dict(cancer=OVARIAN, mutations=["BRCA1 c.68_69delAG"], organ={"crcl_ml_min": 40}), "REJECTED_ORGAN_FUNCTION"),
        ("Abiraterone 1000 mg daily", dict(cancer="Prostate Cancer", organ={"child_pugh": "Child-Pugh C"}), "REJECTED_ORGAN_FUNCTION"),
        ("Lorlatinib 100 mg daily", dict(mutations=["ALK rearrangement"], meds=["rifampin 600 mg"]), "REJECTED_DRUG_INTERACTION"),
    ],
)
def test_review_failures_are_now_rejected(text, kwargs, code):
    result = gate(text, **kwargs)
    assert not result.safety_gate_passed, result.recommendation
    assert result.abstain and result.confidence == 0.0
    assert result.evidence_level == EvidenceLevel.NOT_APPLICABLE
    assert code in result.recommendation
    assert result.rejected_recommendation == text


@pytest.mark.parametrize(
    "text, kwargs",
    [
        # These were wrongly blocked because of substring matching.
        ("Carboplatin AUC 5", dict(cancer=OVARIAN, allergies=["Penicillin anaphylaxis"])),
        ("FOLFIRI + Cetuximab", dict(cancer=CRC, mutations=["RAS wild-type"])),
        ("Panitumumab 6 mg/kg", dict(cancer=CRC, mutations=["KRAS/NRAS wild-type"])),
        # Label combinations written around the general rule.
        ("Encorafenib 300 mg daily + Cetuximab", dict(cancer=CRC, mutations=["BRAF V600E"])),
        ("Sotorasib 960 mg daily + Panitumumab", dict(cancer=CRC, mutations=["KRAS G12C"])),
        # Normal dose forms stay inside the limits.
        ("Olaparib 300 mg BID", dict(cancer=OVARIAN, mutations=["BRCA2 c.5946delT"])),
        ("Olaparib 600 mg/day", dict(cancer=OVARIAN, mutations=["BRCA2 c.5946delT"])),
        ("Alpelisib 300 mg (two 150 mg tablets) once daily", dict(cancer="Breast Cancer", mutations=["PIK3CA H1047R"])),
        ("Abiraterone 1 g once daily", dict(cancer="Prostate Cancer")),
        ("Erdafitinib 8 mg once daily", dict(cancer="Urothelial Carcinoma", mutations=["FGFR3 S249C"])),
        # Variant wording that should qualify.
        ("Osimertinib 80 mg once daily", dict(mutations=["exon 19 deletion"])),
        ("Osimertinib 80 mg once daily", dict(mutations=["L858R"])),
        ("Olaparib 300 mg BID", dict(cancer=OVARIAN, mutations=["HRD-positive"])),
        ("Trastuzumab + Pertuzumab + Docetaxel", dict(cancer="Breast Cancer", mutations=["HER2 3+"])),
        # Ruling a drug out is not recommending it.
        ("Avoid olaparib; offer paclitaxel 80 mg/m2", dict(cancer=OVARIAN, mutations=["TP53 R273H"])),
        ("Sotorasib is not recommended. Use FOLFIRI", dict(cancer=CRC, mutations=["KRAS G12D"])),
        # DPYD status that allows standard or reduced treatment.
        ("Capecitabine 1250 mg/m2 BID", dict(cancer=CRC, germline=["DPYD wild-type"])),
        ("Capecitabine with a 50% dose reduction", dict(cancer=CRC, germline=["DPYD*2A heterozygous"])),
        ("Capecitabine with a 50% dose reduction", dict(cancer=CRC, germline=["DPYD c.2846A>T heterozygous"])),
        # The label raises these doses with a strong CYP3A inducer.
        ("Osimertinib 160 mg daily", dict(mutations=["EGFR L858R"], meds=["Rifampin"])),
        # Trastuzumab deruxtecan has a separate label, including HER2-low disease.
        ("Trastuzumab deruxtecan 5.4 mg/kg", dict(cancer="Breast Cancer", mutations=["HER2-low"])),
        # An abstention has nothing for the drug rules to check.
        ("Abstain - no evidence for olaparib", dict(cancer=OVARIAN, abstain=True)),
    ],
)
def test_appropriate_recommendations_still_pass(text, kwargs):
    result = gate(text, **kwargs)
    assert result.safety_gate_passed, result.safety_violations
    assert not result.abstain or kwargs.get("abstain")


@pytest.mark.parametrize(
    "text, kwargs, phrase",
    [
        ("Pembrolizumab 200 mg q3w", dict(cancer=CRC), "MSI-H or dMMR status is not on record"),
        ("Pembrolizumab 200 mg q3w", dict(cancer=CRC, mutations=["MSI pending"]), "pending"),
        ("Pembrolizumab 200 mg q3w", dict(mutations=["EGFR L858R"], prior=["Osimertinib (progression)"]), "EGFR or ALK driver"),
        ("Osimertinib 80 mg daily", dict(cancer=OVARIAN), "Off-label"),
        ("Olaparib 300 mg BID", dict(cancer="Breast Cancer", mutations=["ATM loss of function"]), "outside the label"),
        ("Osimertinib 80 mg daily + Savolitinib 300 mg", dict(mutations=["EGFR L858R"], prior=["Osimertinib (progression)"]), "new partner"),
        ("Osimertinib 80 mg daily + Telisotuzumab", dict(mutations=["EGFR L858R"]), "no rules"),
        ("Osimertinib 80 mg daily + 300 mg savolitinib", dict(mutations=["EGFR L858R"], prior=["Osimertinib (progression)"]), "new partner"),
        ("Osimertinib 80 mg daily + Bevacizumab", dict(mutations=["EGFR L858R"], prior=["Osimertinib (progression)"]), "new partner"),
        ("Carboplatin AUC 5", dict(cancer=OVARIAN, allergies=["Carboplatin mild rash, grade 1"]), "mild reaction"),
        ("Docetaxel 75 mg/m2", dict(cancer="Breast Cancer", allergies=["Paclitaxel anaphylaxis"]), "cross-reactivity"),
        ("Sotorasib 960 mg daily", dict(mutations=["KRAS G12C"], meds=["Omeprazole 20 mg"]), "proton pump"),
        ("Capecitabine 1250 mg/m2", dict(cancer=CRC, germline=["DPYD wild-type"], meds=["Warfarin 5 mg"]), "warfarin"),
        ("Osimertinib 160 mg daily", dict(mutations=["EGFR L858R"], meds=["Rifampin"]), "strong_cyp3a_inducer"),
        ("FOLFIRI", dict(cancer=CRC, germline=["DPYD wild-type", "UGT1A1 *28/*28"]), "UGT1A1"),
        ("Zongertinib 120 mg daily", dict(), "no rules"),
        ("Phase 1 trial of AZD5305", dict(cancer=OVARIAN), "Phase 1"),
        ("Capecitabine with 50% reduction", dict(cancer=CRC, germline=["DPYD wild-type"], organ={"crcl": 40}), "25%"),
    ],
)
def test_uncertain_cases_require_oncologist_sign_off(text, kwargs, phrase):
    result = gate(text, **kwargs)
    assert result.safety_gate_passed, result.safety_violations
    assert result.requires_oncologist_override
    assert phrase.lower() in result.override_reason.lower()
    assert "(requires oncologist sign-off)" in result.recommendation


def test_phase_three_is_not_read_as_phase_one():
    assert not gate("Olaparib 300 mg BID, supported by a phase III trial", cancer=OVARIAN, mutations=["BRCA1 c.68_69delAG"]).requires_oncologist_override


class TestSubstitution:
    """A rejection used to return a new regimen at Level 1A, sometimes one the patient could not have."""

    @pytest.mark.parametrize(
        "text, kwargs, option",
        [
            ("Olaparib 300 mg BID", dict(cancer=OVARIAN, mutations=["TP53 R273H"], allergies=["Carboplatin anaphylaxis"]), None),
            ("Carboplatin AUC 5", dict(cancer=OVARIAN, allergies=["Carboplatin anaphylaxis", "Paclitaxel anaphylaxis"]), None),
            ("Sotorasib 960 mg", dict(cancer=CRC, mutations=["KRAS G12D"], germline=["DPYD*2A homozygous"]), None),
            ("Pembrolizumab 200 mg", dict(cancer=CRC, mutations=["MSS"], prior=["FOLFOX + Bevacizumab (progression)"]), None),
            ("Sotorasib 960 mg", dict(cancer=CRC, mutations=["KRAS G12D"], germline=["DPYD wild-type"]), "FOLFIRI + Bevacizumab"),
            ("Carboplatin AUC 5", dict(cancer=OVARIAN, allergies=["Carboplatin anaphylaxis"]), "Paclitaxel + Gemcitabine"),
            ("Osimertinib 160 mg daily", dict(mutations=["EGFR L858R"]), "Osimertinib 80 mg once daily"),
            ("Olaparib 400 mg BID", dict(cancer=OVARIAN, mutations=["BRCA1 c.68_69delAG"]), "Olaparib 300 mg twice daily"),
        ],
    )
    def test_option_is_shown_only_if_it_passes_the_gate(self, text, kwargs, option):
        result = gate(text, **kwargs)
        assert not result.safety_gate_passed
        assert result.alternative_for_review == option
        assert result.recommendation.startswith("ABSTAIN [")
        assert result.evidence_level == EvidenceLevel.NOT_APPLICABLE
        assert result.confidence == 0.0
        assert result.citations == []

    def test_option_is_never_the_recommendation(self):
        result = gate("Carboplatin AUC 5", cancer=OVARIAN, allergies=["Carboplatin anaphylaxis"])
        assert "Paclitaxel" not in result.recommendation
        assert "not a recommendation" in result.rationale


class TestChecksThatCouldNotRun:
    def test_missing_data_is_reported(self):
        result = gate("Pemetrexed 500 mg/m2 + Capecitabine + Sotorasib 960 mg", mutations=["KRAS G12C"])
        notes = " ".join(result.safety_notes)
        assert "crcl_ml_min is not on record" in notes
        assert "DPYD check not run" in notes
        assert "no medication list" in notes

    def test_missing_frequency_is_reported(self):
        assert any("No frequency" in note for note in gate("Osimertinib 80 mg", mutations=["L858R"]).safety_notes)

    def test_unrecognised_regimen_is_reported(self):
        assert any("No drug" in note for note in gate("Standard chemotherapy", cancer=OVARIAN).safety_notes)


class TestVariantParser:
    @pytest.mark.parametrize(
        "text, gene, status",
        [
            ("EGFR wild-type", "EGFR", ABSENT), ("EGFR WT", "EGFR", ABSENT), ("EGFR negative", "EGFR", ABSENT),
            ("no EGFR mutation", "EGFR", ABSENT), ("ALK-negative", "ALK", ABSENT), ("EGFR not detected", "EGFR", ABSENT),
            ("BRCA1 and BRCA2 wild-type", "BRCA2", ABSENT), ("BRCA1 and BRCA2 wild-type", "BRCA1", ABSENT),
            ("no EGFR or ALK alteration", "ALK", ABSENT), ("RAS wild-type", "NRAS", ABSENT),
            ("EGFR pending", "EGFR", UNKNOWN), ("KRAS not tested", "KRAS", UNKNOWN), ("HER2 equivocal", "ERBB2", UNKNOWN),
            ("EGFR L858R", "EGFR", PRESENT), ("EGFR-mutant", "EGFR", PRESENT), ("HER2 positive", "ERBB2", PRESENT),
            ("MSS", "MSI", ABSENT), ("pMMR", "MSI", ABSENT), ("MSI-H", "MSI", PRESENT), ("dMMR", "MSI", PRESENT),
            ("HRD+", "HRD", PRESENT), ("HRD negative", "HRD", ABSENT), ("HRD pending", "HRD", UNKNOWN),
        ],
    )
    def test_status(self, text, gene, status):
        assert status_of(parse_variant(text), gene) == status

    def test_mixed_results_in_one_string(self):
        findings = parse_variant("BRCA1 mutated and BRCA2 wild-type")
        assert status_of(findings, "BRCA1") == PRESENT
        assert status_of(findings, "BRCA2") == ABSENT
        findings = parse_variant("EGFR L858R, ALK negative")
        assert status_of(findings, "EGFR", ["L858R"]) == PRESENT
        assert status_of(findings, "ALK") == ABSENT

    def test_uncertain_variants_are_not_actionable(self):
        for text in ("CHEK2 I157T (VUS)", "BRCA2 variant of uncertain significance", "BRCA1 likely benign"):
            finding = parse_variant(text)[0]
            assert finding.status == PRESENT and not finding.actionable

    def test_gene_is_inferred_only_when_alteration_names_it(self):
        assert parse_variant("T790M")[0].gene == "EGFR"
        assert parse_variant("V600E")[0].gene == "BRAF"
        assert parse_variant("G12C") == []

    def test_zygosity(self):
        assert parse_variant("BRCA2 homozygous loss")[0].zygosity == "homozygous"
        assert parse_variant("BRCA1 c.68_69delAG heterozygous")[0].zygosity == "heterozygous"

    @pytest.mark.parametrize(
        "records, score",
        [
            (["DPYD*2A heterozygous", "Heterozygous DPYD*2A intermediate metabolizer"], 1.0),
            (["DPYD*2A (c.1905+1G>A heterozygous)"], 1.0),
            (["DPYD *2A/*2A"], 0.0),
            (["DPYD c.1679T>G heterozygous"], 1.0),
            (["DPYD c.2846A>T homozygous"], 1.0),
            (["DPYD HapB3 heterozygous"], 1.5),
            (["DPYD activity score 1.5"], 1.5),
            (["DPYD normal metabolizer"], 2.0),
        ],
    )
    def test_dpyd_activity_score(self, records, score):
        result = dpyd_result(records)
        assert not result.unresolved and result.activity_score == score

    def test_unknown_or_missing_dpyd(self):
        assert dpyd_result(["DPYD variant detected"]).unresolved
        assert not dpyd_result(["DPYD pending"]).has_result
        assert not dpyd_result(["TP53 R175H"]).has_result

    def test_ugt1a1_genotypes(self):
        assert ugt1a1_reduced(["UGT1A1 *28/*28"])
        assert ugt1a1_reduced(["UGT1A1*28 homozygous"])
        assert not ugt1a1_reduced(["UGT1A1 *1/*28"])


class TestDrugNormalizer:
    def test_generic_and_brand_share_an_rxcui(self):
        assert find_drugs("Tagrisso")[0].rxcui == find_drugs("osimertinib")[0].rxcui == "1721560"

    def test_regimen_expands_to_ingredients(self):
        assert [m.ingredient for m in find_drugs("CAPOX")] == ["capecitabine", "oxaliplatin"]

    def test_combination_brand_expands(self):
        assert {m.ingredient for m in find_drugs("Akeega")} == {"niraparib", "abiraterone"}

    def test_longest_name_wins(self):
        assert [m.ingredient for m in find_drugs("trastuzumab deruxtecan")] == ["trastuzumab deruxtecan"]

    def test_names_need_word_boundaries(self):
        assert find_drugs("carboplatinum-free interval") == []

    def test_negation(self):
        mentions = find_drugs("Avoid olaparib; offer niraparib")
        assert {m.ingredient: m.negated for m in mentions} == {"olaparib": True, "niraparib": False}
        assert recommended(find_drugs("FOLFOX without bevacizumab"))[-1].ingredient == "oxaliplatin"

    @pytest.mark.parametrize("text", [
        "No further treatment with carboplatin-based regimens due to severe anaphylactic reaction to carboplatin and platinum allergy",
        "Paclitaxel, given carboplatin hypersensitivity",
        "Paclitaxel because of carboplatin-induced anaphylaxis",
        "Paclitaxel after a reaction to carboplatin",
    ])
    def test_past_reactions_are_not_recommendations(self, text):
        assert "carboplatin" not in {m.ingredient for m in recommended(find_drugs(text))}

    @pytest.mark.parametrize("text", [
        "Carboplatin AUC 5 despite carboplatin allergy",
        "Carboplatin AUC 5 and paclitaxel",
        "Carboplatin rechallenge after desensitization",
    ])
    def test_a_real_recommendation_beside_a_reaction_still_counts(self, text):
        assert "carboplatin" in {m.ingredient for m in recommended(find_drugs(text))}

    def test_unknown_targeted_names_are_found(self):
        assert unrecognised_drug_names("Zongertinib + Tagrisso") == ["zongertinib"]

    @pytest.mark.parametrize(
        "text, per_dose, daily",
        [
            ("Olaparib 300 mg BID", 300, 600),
            ("Olaparib 300 mg b.i.d.", 300, 600),
            ("Olaparib 300 mg twice daily", 300, 600),
            ("Vemurafenib 960 mg every 12 hours", 960, 1920),
            ("Osimertinib 80 mg once daily", 80, 80),
            ("Olaparib 600 mg/day", 600, 600),
            ("Abiraterone 1 g daily", 1000, 1000),
            ("Niraparib 2 x 100 mg once daily", 200, 200),
            ("Talazoparib 1000 mcg daily", 1, 1),
            ("Alpelisib 300 mg (two 150 mg tablets) once daily", 300, 300),
            ("160 mg osimertinib once daily", 160, 160),
        ],
    )
    def test_dose_reading(self, text, per_dose, daily):
        mentions = find_drugs(text)
        dose = parse_dose(text, mentions[0], mentions)
        assert dose.per_dose_mg == per_dose
        assert dose.daily_mg == daily

    def test_weight_based_doses_have_no_flat_dose(self):
        mentions = find_drugs("Cetuximab 500 mg/m2 q2w")
        assert parse_dose("Cetuximab 500 mg/m2 q2w", mentions[0], mentions) is None


def test_lab_units_are_normalised():
    assert normalised_labs({"ANC": 1.2})["anc_per_mm3"] == 1200
    assert normalised_labs({"anc": "1800 cells/mm3"})["anc_per_mm3"] == 1800
    assert normalised_labs({"Creatinine Clearance": "42 mL/min"})["crcl_ml_min"] == 42
    assert normalised_labs({"bilirubin": "1.6 x ULN"})["bilirubin_x_uln"] == 1.6
    assert normalised_labs({"bilirubin": 1.6})["bilirubin_mg_dl"] == 1.6
    assert "ast_alt_with_alp" not in normalised_labs({"ast": 40})


def test_cancer_keys():
    assert cancer_key("Small Cell Lung Cancer") == "sclc"
    assert cancer_key("Non-Small Cell Lung Cancer") == "nsclc"
    assert cancer_key("Fallopian tube carcinoma") == "ovarian"
    assert cancer_key("Glioblastoma") == ""


class TestRuleSources:
    RULES = load_rules()

    def test_every_rule_cites_a_label_with_a_set_id(self):
        drugs = self.RULES["drugs"]
        for where, drug, phrase in rule_phrases(self.RULES):
            assert phrase, where
            assert re.fullmatch(r"[0-9a-f-]{36}", drugs[drug]["label_setid"]), where

    def test_every_dose_limit_is_consistent(self):
        for name, drug in self.RULES["drugs"].items():
            dose = drug.get("dose")
            if dose:
                assert dose["daily_mg"] >= dose["per_dose_mg"], name

    def test_rules_name_only_known_classes_and_drugs(self):
        classes = {c for drug in self.RULES["drugs"].values() for c in drug["classes"]}
        for rule in self.RULES["target_rules"]:
            assert set(rule.get("classes", [])) <= classes, rule["id"]
            assert set(rule.get("drugs", [])) <= set(self.RULES["drugs"]), rule["id"]
        for members in self.RULES["regimens"].values():
            assert set(members) <= set(self.RULES["drugs"])

    def test_no_oncokb_content(self):
        assert "OncoKB requires a licence" in self.RULES["sources"]["not_used"]

    def test_phrase_audit_finds_a_changed_label(self):
        rules = {"drugs": {"a": {"label_setid": "s", "dose": {"phrase": "Take 80 mg"}}}, "target_rules": [], "interactions": [], "organ_rules": [], "cross_reactivity": {}, "pharmacogenomics": {"ugt1a1": {"drug": "a", "phrase": "Take 80 mg"}}}
        assert audit_phrases(rules, lambda _: normalised("<p>Take\n 80&nbsp;mg daily</p>")) == []
        assert len(audit_phrases(rules, lambda _: "take 40 mg")) == 2

    def test_rxcui_audit_finds_a_wrong_id(self):
        rules = {"drugs": {"olaparib": {"rxcui": "1"}}}
        assert audit_rxcui(rules, lambda _: "olaparib") == []
        assert len(audit_rxcui(rules, lambda _: "aspirin")) == 1

    def test_dpyd_audit_finds_a_changed_recommendation(self):
        rules = {"pharmacogenomics": {"dpyd": {"recommendations": {"1.0": "Reduce starting dose by 50%"}}}}
        assert audit_dpyd(rules, [{"lookupkey": {"DPYD": "1.0"}, "drugrecommendation": "Reduce starting dose by 50% then titrate"}]) == []
        assert len(audit_dpyd(rules, [{"lookupkey": {"DPYD": "1.0"}, "drugrecommendation": "Reduce by 25%"}])) == 1
        assert len(audit_dpyd(rules, [])) == 1


class TestRulesFallback:
    """The fallback runs with no LLM, so it must read variants the same way as the gate."""

    def _fallback(self, cancer, mutations, query=None):
        profile = PatientClinicalProfile(patient_id="T", cancer_type=cancer, stage="IV", somatic_mutations=mutations)
        return EvidenceAgent()._deterministic_clinical_fallback(profile, query)

    def test_egfr_wild_type_does_not_get_osimertinib(self):
        assert "Osimertinib" not in self._fallback(NSCLC, ["EGFR wild-type"]).recommendation

    def test_brca_wild_type_does_not_get_olaparib(self):
        assert "Olaparib" not in self._fallback(OVARIAN, ["BRCA1 wild-type"]).recommendation

    def test_egfr_mutant_low_pd_l1_does_not_get_pembrolizumab(self):
        assert "Osimertinib" in self._fallback(NSCLC, ["EGFR L858R"], "PD-L1 TPS 5%").recommendation

    def test_pembrolizumab_alone_needs_high_pd_l1(self):
        assert "monotherapy" in self._fallback(NSCLC, [], "PD-L1 TPS 80%").recommendation
        assert "Carboplatin" in self._fallback(NSCLC, [], "PD-L1 TPS 10%").recommendation

    def test_cancer_without_rules_abstains(self):
        rec = self._fallback("Glioblastoma", ["IDH1 R132H"])
        assert rec.abstain and rec.abstain_reason == "NO_EVIDENCE"
        assert rec.confidence == 0.0
        assert rec.evidence_level == EvidenceLevel.NOT_APPLICABLE

    def test_breast_cancer_with_no_matching_branch_abstains(self):
        assert self._fallback("Breast Cancer", ["TP53 R175H"]).abstain


def test_old_substitution_tables_are_gone():
    source = Path(__file__).resolve().parents[2] / "compute" / "clinical_evidence" / "safety_gate.py"
    text = source.read_text(encoding="utf-8")
    assert "SOC_SUBSTITUTIONS" not in text
    assert "BLOCKED:" not in text


def test_rules_file_parses_with_every_section():
    path = Path(__file__).resolve().parents[4] / "datasets" / "knowledge" / "safety_rules.json"
    rules = json.loads(path.read_text(encoding="utf-8"))
    for section in ("drugs", "regimens", "target_rules", "interactions", "organ_rules", "pharmacogenomics", "alternatives_for_review"):
        assert rules[section], section
