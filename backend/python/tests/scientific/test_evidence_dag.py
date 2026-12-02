"""
backend/python/tests/scientific/test_evidence_dag.py

Runs the evidence pipeline offline, with fictional passages and a scripted model. The questions are
whether a made-up citation, quote, number or drug can get through, and whether nothing is invented
when evidence or a model is missing.
"""

import json
from unittest.mock import patch

from backend.python.compute.clinical_evidence.safety_gate import DeterministicSafetyGate
from backend.python.compute.clinical_evidence.schemas import EvidenceRecommendation, PatientClinicalProfile
from backend.python.compute.evidence_rag.pipeline import SYSTEM_PROMPT, EvidencePipeline
from backend.python.compute.evidence_rag.retrieval import (
    build_plan,
    pubmed_queries,
    disease_of,
    is_sufficient,
    rank_passages,
    select_passages,
    short_alteration,
)
from backend.python.compute.evidence_rag.schemas import AGAINST, SUPPORTS, TRIAL_OPTION, GroundedAnswer, GroundedClaim, Passage
from backend.python.compute.evidence_rag.sources import (
    EvidenceSources,
    SourceError,
    parse_civic_item,
    parse_fda_label,
    parse_pubmed_xml,
)
from backend.python.compute.evidence_rag.verification import quote_match, verify_answer

SENSITIVE_TEXT = "EGFR L858R in Lung Non-small Cell Carcinoma. Therapy: Osimertinib. Osimertinib improved progression-free survival to 18.9 months in patients with EGFR L858R."
RESISTANT_TEXT = "EGFR L858R in Lung Non-small Cell Carcinoma. Therapy: Gefitinib. Patients with this alteration were resistant to gefitinib after prior exposure in this cohort."
SENSITIVE_QUOTE = "Osimertinib improved progression-free survival to 18.9 months"


def civic_passage(text=SENSITIVE_TEXT, stance=SUPPORTS, therapy="Osimertinib", number="1", disease="Lung Non-small Cell Carcinoma"):
    return Passage(
        evidence_id=f"CIVIC:EID{number}", source="civic", title="Fictional study", text=text, url="https://example.org",
        pmid=f"1000000{number}", tier=1, stance=stance, disease=disease, therapies=[therapy],
    )


class FakeSources:
    def __init__(self, civic=None, pubmed=None, trials=None, label=None, fail=(), moalmanac=None):
        self._civic, self._pubmed, self._trials, self._label = civic or [], pubmed or [], trials or [], label
        self._moalmanac = moalmanac or []
        self.fail = set(fail)
        self.calls = []

    def _check(self, name, arg):
        self.calls.append((name, arg))
        if name in self.fail:
            raise SourceError(f"{name} unavailable")

    def civic(self, term, gene_level=False):
        self._check("civic", term)
        return self._civic

    def moalmanac(self, gene, alteration):
        self._check("moalmanac", f"{gene} {alteration}")
        return self._moalmanac

    def fda_label(self, drug):
        self._check("fda_label", drug)
        return self._label

    def pubmed(self, query, retmax=12):
        self._check("pubmed", query)
        return self._pubmed

    def trials(self, condition, term, page_size=5):
        self._check("clinicaltrials", f"{condition} {term}")
        return self._trials


def profile(**changes):
    values = dict(
        patient_id="SECRET-PATIENT-ID", cancer_type="Non-Small Cell Lung Cancer", stage="Stage IV",
        somatic_mutations=["EGFR L858R"], organ_function={"eGFR": 80},
    )
    values.update(changes)
    return PatientClinicalProfile(**values)


def scripted(*answers):
    queue = list(answers)
    prompts = []

    def generate(system, prompt):
        prompts.append(prompt)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    generate.prompts = prompts
    return generate


def good_answer(**changes):
    values = dict(
        recommendation="Osimertinib",
        claims=[GroundedClaim(statement="Osimertinib improved progression-free survival to 18.9 months.", evidence_ids=["CIVIC:EID1"], quote=SENSITIVE_QUOTE)],
    )
    values.update(changes)
    return GroundedAnswer(**values)


def run(answer_or_generate, **source_args):
    generate = answer_or_generate if callable(answer_or_generate) else scripted(answer_or_generate)
    sources = FakeSources(**(source_args or {"civic": [civic_passage()]}))
    return EvidencePipeline(sources=sources, generate=generate, provider="fake", model="fake").run(profile()), sources, generate


def test_grounded_answer_passes_and_citations_come_from_the_source():
    result, _, _ = run(good_answer())
    assert result.status == "RECOMMENDED"
    assert result.recommendation.recommendation.startswith("Osimertinib")
    assert result.recommendation.cited_pmids == ["10000001"]
    assert result.recommendation.confidence is None
    assert "[CIVIC:EID1]" in result.recommendation.rationale
    assert [t.node for t in result.trace] == [
        "intake", "normalize_variants", "structured_lookup", "literature_search", "sufficiency_check",
        "rank_evidence", "generate", "verify_claims", "resistance_check", "rule_gate",
    ]


def test_invented_citation_is_rejected():
    bad = good_answer(claims=[GroundedClaim(statement="Osimertinib works.", evidence_ids=["PMID:99999999"], quote=SENSITIVE_QUOTE)])
    result, _, _ = run(bad)
    assert result.status == "ABSTAINED"
    assert result.recommendation.abstain_reason == "REJECTED_UNGROUNDED"
    assert result.recommendation.rejected_recommendation == "Osimertinib"
    assert "99999999" not in json.dumps(result.recommendation.cited_pmids)


def test_quote_not_in_the_source_is_rejected():
    bad = good_answer(claims=[GroundedClaim(statement="Osimertinib improved survival.", evidence_ids=["CIVIC:EID1"], quote="This drug cured every patient in a very large trial")])
    result, _, _ = run(bad)
    assert result.recommendation.abstain_reason == "REJECTED_UNGROUNDED"
    assert any("quote" in p for c in result.verification.claims for p in c.problems)


def test_number_not_in_the_source_is_rejected():
    bad = good_answer(claims=[GroundedClaim(statement="Osimertinib improved progression-free survival to 42.5 months.", evidence_ids=["CIVIC:EID1"], quote=SENSITIVE_QUOTE)])
    result, _, _ = run(bad)
    assert result.recommendation.abstain_reason == "REJECTED_UNGROUNDED"
    assert any("42.5" in p for c in result.verification.claims for p in c.problems)


def test_drug_the_evidence_never_mentions_is_rejected():
    result, _, _ = run(good_answer(recommendation="Olaparib"))
    assert result.recommendation.abstain_reason == "REJECTED_UNGROUNDED"


def test_evidence_against_a_drug_cannot_support_it():
    passages = [civic_passage(), civic_passage(RESISTANT_TEXT, AGAINST, "Gefitinib", "2")]
    answer = GroundedAnswer(recommendation="Gefitinib", claims=[GroundedClaim(
        statement="Patients with this alteration were resistant to gefitinib.", evidence_ids=["CIVIC:EID2"],
        quote="Patients with this alteration were resistant to gefitinib",
    )])
    result, _, _ = run(answer, civic=passages)
    assert result.recommendation.abstain_reason == "REJECTED_UNGROUNDED"
    assert any("against" in p for p in result.verification.problems)


def test_recruiting_trial_does_not_prove_a_drug_works():
    trial = Passage(evidence_id="NCT-EXAMPLE", source="clinicaltrials", title="Fictional", text="Recruiting trial of Amivantamab in non-small cell lung cancer with EGFR L858R, phase 3.",
                    url="https://example.org", nct_id="NCT-EXAMPLE", tier=4, stance=TRIAL_OPTION, disease="Non-small cell lung cancer", therapies=["Amivantamab"])
    answer = GroundedAnswer(recommendation="Amivantamab", claims=[GroundedClaim(statement="Amivantamab is studied in lung cancer.", evidence_ids=["NCT-EXAMPLE"], quote="Recruiting trial of Amivantamab in non-small cell lung cancer")])
    result, _, _ = run(answer, civic=[civic_passage()], trials=[trial])
    assert result.status == "ABSTAINED"
    assert any("recruiting trial" in p for p in result.verification.problems)


def test_a_failed_answer_gets_one_repair_and_can_pass():
    bad = good_answer(claims=[GroundedClaim(statement="Osimertinib works.", evidence_ids=["PMID:99999999"], quote="nothing like the source text at all here")])
    generate = scripted(bad, good_answer())
    result, _, _ = run(generate)
    assert result.repair_attempted
    assert len(generate.prompts) == 2
    assert "failed these checks" in generate.prompts[1]
    assert result.status == "RECOMMENDED"


def test_rule_gate_still_blocks_a_well_cited_drug():
    gated_profile = profile(allergies_hypersensitivities=["Osimertinib anaphylaxis"])
    generate = scripted(good_answer())
    result = EvidencePipeline(sources=FakeSources(civic=[civic_passage()]), generate=generate, provider="fake", model="fake").run(gated_profile)
    assert result.status == "ABSTAINED"
    assert result.recommendation.safety_gate_passed is False
    assert result.recommendation.abstain_reason == "REJECTED_HYPERSENSITIVITY_CONTRAINDICATION"
    assert result.verification.passed


def test_gate_rejects_citations_outside_the_retrieved_set():
    rec = EvidenceRecommendation(recommendation="Osimertinib", cited_pmids=["12345678"], source="evidence_dag")
    checked = DeterministicSafetyGate.evaluate(profile(), rec, retrieved_ids={"10000001"})
    assert "REJECTED_CITATION_NOT_RETRIEVED" in checked.reason_codes
    allowed = EvidenceRecommendation(recommendation="Osimertinib", cited_pmids=["10000001"], source="evidence_dag")
    assert "REJECTED_CITATION_NOT_RETRIEVED" not in DeterministicSafetyGate.evaluate(profile(), allowed, retrieved_ids={"10000001"}).reason_codes


def test_no_evidence_means_no_model_call():
    generate = scripted(good_answer())
    result, sources, _ = run(generate, civic=[], pubmed=[])
    assert result.status == "INSUFFICIENT_EVIDENCE"
    assert generate.prompts == []
    assert result.follow_up_searches == 2
    assert result.recommendation.recommendation.startswith("ABSTAIN")
    assert sum(1 for name, _ in sources.calls if name == "pubmed") >= 3


def test_sources_down_means_no_answer_from_memory():
    generate = scripted(good_answer())
    result, _, _ = run(generate, fail=("civic", "moalmanac", "pubmed", "clinicaltrials", "fda_label"))
    assert result.status == "SOURCES_UNAVAILABLE"
    assert generate.prompts == []
    assert set(result.source_errors) >= {"civic", "pubmed", "clinicaltrials"}


def test_one_source_down_is_reported_and_the_run_continues():
    result, _, _ = run(good_answer(), civic=[civic_passage()], fail=("pubmed",))
    assert result.status == "RECOMMENDED"
    assert "pubmed" in result.source_errors


def test_no_model_shows_evidence_only():
    pipeline = EvidencePipeline(sources=FakeSources(civic=[civic_passage()]))
    pipeline.generate = None
    result = pipeline.run(profile())
    assert result.status == "EVIDENCE_ONLY"
    assert result.recommendation.abstain_reason == "NO_LLM"
    assert [p.evidence_id for p in result.evidence] == ["CIVIC:EID1"]


def test_model_failure_abstains_without_falling_back():
    def broken(system, prompt):
        raise TimeoutError("no reply")
    result, _, _ = run(broken)
    assert result.recommendation.abstain_reason == "LLM_FAILED"


def test_model_abstention_is_kept():
    result, _, _ = run(GroundedAnswer(abstain=True, abstain_reason="Evidence is from another disease"))
    assert result.status == "ABSTAINED"
    assert result.recommendation.abstain_reason == "MODEL_ABSTAINED"
    assert "another disease" in result.recommendation.rationale


def test_patient_identity_is_never_sent_to_sources_or_model():
    result, sources, generate = run(good_answer())
    sent = json.dumps(sources.calls) + " ".join(generate.prompts) + SYSTEM_PROMPT
    assert "SECRET-PATIENT-ID" not in sent
    assert result.status == "RECOMMENDED"


def test_wild_type_and_uncertain_results_are_not_searched_as_targets():
    plan = build_plan(profile(somatic_mutations=["EGFR wild-type", "BRCA1 VUS", "KRAS G12C"]), None)
    assert plan.genes == ["KRAS"]


def test_variant_normalization():
    assert short_alteration("p.Leu858Arg") == "L858R"
    assert short_alteration("p.L858R") == "L858R"
    assert short_alteration("G12C") == "G12C"
    assert short_alteration("c.5266dupC") is None
    assert build_plan(profile(somatic_mutations=["EGFR p.Leu858Arg"]), None).variants[0].alteration == "L858R"
    assert build_plan(profile(), "Consider osimertinib").drugs == ["osimertinib"]


def test_disease_matching_separates_small_cell_from_non_small_cell():
    assert disease_of("Non-Small Cell Lung Cancer")[0] == "non-small cell lung cancer"
    assert disease_of("Small Cell Lung Cancer")[0] == "small cell lung cancer"
    assert disease_of("High-Grade Serous Ovarian Cancer")[0] == "ovarian cancer"


def test_sufficiency_needs_this_disease_and_gene():
    plan = build_plan(profile(), None)
    assert is_sufficient([civic_passage()], plan)
    assert not is_sufficient([civic_passage(disease="Melanoma", text="EGFR L858R in Melanoma. Therapy: Osimertinib. Described in melanoma.")], plan)


def test_ranking_prefers_this_disease_and_keeps_contrary_evidence():
    plan = build_plan(profile(), None)
    other = civic_passage("EGFR L858R in Melanoma. Therapy: Osimertinib. Osimertinib was tried in melanoma.", disease="Melanoma", number="3")
    against = civic_passage(RESISTANT_TEXT, AGAINST, "Gefitinib", "2")
    ranked = rank_passages([other, civic_passage(), against], plan)
    assert ranked[-1].evidence_id == "CIVIC:EID3"
    assert "CIVIC:EID2" in [p.evidence_id for p in select_passages(ranked, plan)]


def test_quote_matching():
    assert quote_match(SENSITIVE_QUOTE, SENSITIVE_TEXT) == "exact"
    assert quote_match(SENSITIVE_QUOTE.upper(), SENSITIVE_TEXT) == "exact"
    assert quote_match("short", SENSITIVE_TEXT) == "none"
    assert quote_match("Osimertinib improved overall survival in everyone everywhere", SENSITIVE_TEXT) == "none"


def test_parse_civic_item_reads_stance_and_drops_two_alteration_profiles():
    node = {
        "id": 7, "name": "EID7", "description": "Fictional description.", "evidenceDirection": "SUPPORTS", "evidenceLevel": "A",
        "significance": "RESISTANCE", "therapies": [{"name": "Gefitinib"}], "disease": {"name": "Lung"},
        "molecularProfile": {"name": "EGFR T790M"}, "source": {"citationId": "123", "sourceType": "PUBMED", "title": "T", "publicationYear": 2020},
    }
    passage = parse_civic_item(node, "EGFR T790M")
    assert passage.stance == AGAINST and passage.pmid == "123" and passage.tier == 1 and "Gefitinib" in passage.text
    assert parse_civic_item({**node, "molecularProfile": {"name": "EGFR T790M AND MET Amplification"}}, "EGFR T790M") is None
    assert parse_civic_item({**node, "molecularProfile": {"name": "EGFR Expression"}}, "EGFR", gene_level=True) is None
    assert parse_civic_item({**node, "molecularProfile": {"name": "EGFR Mutation"}}, "EGFR", gene_level=True) is not None


def test_parse_fda_label_ignores_other_products():
    other = {"set_id": "a", "openfda": {"generic_name": ["AMIVANTAMAB-VMJW"]}, "indications_and_usage": ["mentions osimertinib"]}
    combo = {"set_id": "b", "openfda": {"generic_name": ["PEMBROLIZUMAB AND BERAHYALURONIDASE ALFA-PMPH"]}, "indications_and_usage": ["x"]}
    own = {"set_id": "c", "openfda": {"generic_name": ["OLAPARIB"], "brand_name": ["Lynparza"]}, "indications_and_usage": ["Lynparza is indicated"]}
    assert parse_fda_label([other], "osimertinib") is None
    assert parse_fda_label([combo], "pembrolizumab") is None
    assert parse_fda_label([other, own], "olaparib").evidence_id == "FDA:c"


def test_parse_pubmed_xml_keeps_labels_and_sets_tier():
    xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>111</PMID><Article><ArticleTitle>Fictional <i>title</i></ArticleTitle>
    <Abstract><AbstractText Label="RESULTS">Median 5.5 months.</AbstractText></Abstract>
    <PublicationTypeList><PublicationType>Randomized Controlled Trial</PublicationType></PublicationTypeList></Article></MedlineCitation></PubmedArticle>
    <PubmedArticle><MedlineCitation><PMID>222</PMID><Article><ArticleTitle>No abstract</ArticleTitle></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""
    passages = parse_pubmed_xml(xml)
    assert [p.evidence_id for p in passages] == ["PMID:111"]
    assert passages[0].tier == 1 and passages[0].title == "Fictional title" and "RESULTS: Median 5.5 months." in passages[0].text


def test_source_failure_is_raised_not_hidden(tmp_path):
    sources = EvidenceSources(cache_dir=tmp_path)
    with patch("urllib.request.urlopen", side_effect=OSError("offline")), patch("time.sleep"):
        try:
            sources.pubmed("anything")
            raised = False
        except SourceError:
            raised = True
    assert raised


def test_responses_are_cached_on_disk(tmp_path):
    sources = EvidenceSources(cache_dir=tmp_path)
    sources._store("request", "body")
    with patch("urllib.request.urlopen", side_effect=AssertionError("must not call the network")):
        assert sources._fetch("request") == "body"


def test_verify_answer_reports_supported_drugs():
    plan = build_plan(profile(), None)
    result = verify_answer(good_answer(), [civic_passage()], plan)
    assert result.passed and result.supported_drugs == ["osimertinib"]


def test_registry_runs_the_pipeline_and_reads_dashboard_labs():
    from backend.python.compute.registry import ComputeRegistry
    captured = {}

    class FakePipeline:
        def run(self, profile, focus=None):
            captured["organ_function"] = profile.organ_function
            captured["focus"] = focus
            return EvidencePipeline(sources=FakeSources(civic=[civic_passage()]), generate=scripted(good_answer()), provider="fake", model="fake").run(profile, focus)

    patient = {"id": "x", "diagnosis": "Non-Small Cell Lung Cancer", "stage": "IV", "variants": ["EGFR L858R"], "labs": {"eGFR": 70}}
    with patch("backend.python.compute.evidence_rag.EvidencePipeline", FakePipeline):
        response = ComputeRegistry.run_evidence_recommend({"mode": "evidence_dag", "patient": patient, "target_drug_or_query": "Osimertinib"})
    assert captured == {"organ_function": {"eGFR": 70}, "focus": "Osimertinib"}
    assert response["evidence_dag"]["status"] == "RECOMMENDED"
    assert response["recommendation"]["source"] == "evidence_dag"


def test_gate_reads_dashboard_lab_names():
    from backend.python.compute.clinical_evidence.safety_gate import normalised_labs
    labs = normalised_labs({"bilirubin_xULN": 2.0, "ANC": 2400})
    assert labs["bilirubin_x_uln"] == 2.0
    assert labs["anc_per_mm3"] == 2400


def pubmed_passage(pmid="12345678", text="Osimertinib improved progression-free survival to 18.9 months in patients with EGFR L858R non-small cell lung cancer."):
    return Passage(evidence_id=f"PMID:{pmid}", source="pubmed", title="Fictional trial", text=text, url="https://example.org", pmid=pmid, tier=1)


def test_id_written_differently_still_finds_its_source():
    plan = build_plan(profile(), None)
    for written in ("12345678", "PMID 12345678", "[PMID:12345678]", "pmid:12345678"):
        answer = good_answer(claims=[GroundedClaim(statement="Osimertinib improved survival.", evidence_ids=[written], quote=SENSITIVE_QUOTE)])
        result = verify_answer(answer, [pubmed_passage()], plan)
        assert result.passed, written
        assert result.claims[0].evidence_ids == ["PMID:12345678"]


def test_several_ids_in_one_string_are_each_checked():
    plan = build_plan(profile(), None)
    answer = good_answer(claims=[GroundedClaim(statement="Osimertinib improved survival.", evidence_ids=["PMID:12345678, PMID:99999999"], quote=SENSITIVE_QUOTE)])
    claim = verify_answer(answer, [pubmed_passage()], plan).claims[0]
    assert not claim.verified
    assert any("99999999" in problem for problem in claim.problems)


def test_a_different_number_is_still_not_an_id_match():
    plan = build_plan(profile(), None)
    answer = good_answer(claims=[GroundedClaim(statement="Osimertinib improved survival.", evidence_ids=["1234567"], quote=SENSITIVE_QUOTE)])
    assert not verify_answer(answer, [pubmed_passage()], plan).passed


def test_a_drug_label_alone_cannot_support_a_targeted_recommendation():
    plan = build_plan(profile(somatic_mutations=["STK11 Mutation"]), None)
    label = pubmed_passage(text="Atezolizumab is indicated for non-small cell lung cancer in adult patients after chemotherapy.")
    answer = GroundedAnswer(recommendation="Atezolizumab", claims=[GroundedClaim(
        statement="Atezolizumab is indicated for non-small cell lung cancer.", evidence_ids=["PMID:12345678"],
        quote="Atezolizumab is indicated for non-small cell lung cancer",
    )])
    result = verify_answer(answer, [label], plan)
    assert not result.passed
    assert any("STK11" in problem for problem in result.problems)


def test_a_rarely_targeted_gene_does_not_block_standard_treatment():
    plan = build_plan(profile(somatic_mutations=["TP53 R175H"]), None)
    paper = pubmed_passage(text="Osimertinib improved progression-free survival to 18.9 months in non-small cell lung cancer.")
    assert verify_answer(good_answer(claims=[GroundedClaim(statement="Osimertinib improved survival.", evidence_ids=["PMID:12345678"], quote=SENSITIVE_QUOTE)]), [paper], plan).passed


def test_fda_label_is_not_marked_as_support_for_an_alteration():
    own = {"set_id": "c", "openfda": {"generic_name": ["OLAPARIB"]}, "indications_and_usage": ["Lynparza is indicated"]}
    assert parse_fda_label([own], "olaparib").stance == "neutral"


def test_question_about_a_drug_also_searches_for_resistance():
    plan = build_plan(profile(somatic_mutations=["STK11 Mutation"]), "Consider atezolizumab")
    queries = pubmed_queries(plan, 0)
    assert any("atezolizumab" in q and "STK11" in q and "resistance" in q for q in queries)


def test_braf_v600_without_a_letter_satisfies_the_v600_rule_and_wild_type_does_not():
    allowed = EvidenceRecommendation(recommendation="Dabrafenib plus trametinib", source="evidence_dag")
    melanoma = dict(cancer_type="Melanoma")
    assert DeterministicSafetyGate.evaluate(profile(somatic_mutations=["BRAF V600"], **melanoma), allowed, retrieved_ids=set()).passed
    assert not DeterministicSafetyGate.evaluate(profile(somatic_mutations=["BRAF wild-type"], **melanoma), allowed, retrieved_ids=set()).passed
    assert not DeterministicSafetyGate.evaluate(profile(somatic_mutations=["BRAF L505H"], **melanoma), allowed, retrieved_ids=set()).passed


RESISTANT_DRUG_ANSWER = GroundedAnswer(recommendation="Gefitinib", claims=[GroundedClaim(
    statement="Gefitinib improved response in EGFR L858R non-small cell lung cancer.", evidence_ids=["PMID:12345678"],
    quote="Gefitinib improved response in EGFR L858R non-small cell lung cancer",
)])
GEFITINIB_PAPER = "Gefitinib improved response in EGFR L858R non-small cell lung cancer in this fictional study."


def test_known_resistance_blocks_a_drug_even_when_its_claims_verify():
    against = civic_passage(RESISTANT_TEXT, AGAINST, "Gefitinib", "2")
    result, _, _ = run(RESISTANT_DRUG_ANSWER, civic=[civic_passage(), against], pubmed=[pubmed_passage(text=GEFITINIB_PAPER)])
    assert result.verification.passed
    assert result.status == "ABSTAINED"
    assert result.recommendation.abstain_reason == "REJECTED_KNOWN_RESISTANCE"
    assert result.recommendation.safety_gate_passed is False
    assert result.recommendation.rejected_recommendation == "Gefitinib"
    assert "CIVIC:EID2" in result.recommendation.rationale


def test_resistance_in_another_disease_does_not_block():
    other = civic_passage(RESISTANT_TEXT.replace("Lung Non-small Cell Carcinoma", "Melanoma"), AGAINST, "Gefitinib", "2", disease="Melanoma")
    result, _, _ = run(RESISTANT_DRUG_ANSWER, civic=[civic_passage(), other], pubmed=[pubmed_passage(text=GEFITINIB_PAPER)])
    assert result.status == "RECOMMENDED"


def test_preclinical_resistance_does_not_block():
    weak = civic_passage(RESISTANT_TEXT, AGAINST, "Gefitinib", "2")
    weak.tier = 3
    result, _, _ = run(RESISTANT_DRUG_ANSWER, civic=[civic_passage(), weak], pubmed=[pubmed_passage(text=GEFITINIB_PAPER)])
    assert result.status == "RECOMMENDED"


def test_evidence_both_ways_needs_sign_off_and_is_reported():
    against = civic_passage(RESISTANT_TEXT, AGAINST, "Gefitinib", "2")
    supporting = civic_passage(GEFITINIB_PAPER, SUPPORTS, "Gefitinib", "3")
    result, _, _ = run(RESISTANT_DRUG_ANSWER, civic=[civic_passage(), against, supporting], pubmed=[pubmed_passage(text=GEFITINIB_PAPER)])
    assert result.status == "RECOMMENDED"
    assert result.recommendation.requires_oncologist_override
    assert result.recommendation.recommendation.endswith("(requires oncologist sign-off)")
    assert any("both ways" in note for note in result.recommendation.safety_notes)


def test_gene_level_support_does_not_excuse_resistance_of_the_exact_alteration():
    from backend.python.compute.evidence_rag.resistance import Record, check_drug
    plan = build_plan(profile(), None)
    against = civic_passage(RESISTANT_TEXT, AGAINST, "Gefitinib", "2")
    general = civic_passage(GEFITINIB_PAPER, SUPPORTS, "Gefitinib", "3")
    assert check_drug("gefitinib", [Record(against, True), Record(general, False)], plan).blocked
    assert not check_drug("gefitinib", [Record(against, True), Record(general, True)], plan).blocked
    assert not check_drug("gefitinib", [Record(against, False), Record(general, False)], plan).blocked


def test_resistance_check_stops_when_nothing_can_be_looked_up():
    class GoesDownAfterRetrieval(FakeSources):
        down = False

        def civic(self, term, gene_level=False):
            if self.down:
                raise SourceError("down")
            return [civic_passage()]

        def moalmanac(self, gene, alteration):
            if self.down:
                raise SourceError("down")
            return []

    sources = GoesDownAfterRetrieval()

    def generate(system, prompt):
        sources.down = True
        return good_answer()

    result = EvidencePipeline(sources=sources, generate=generate, provider="fake", model="fake").run(profile())
    assert result.recommendation.abstain_reason == "RESISTANCE_CHECK_UNAVAILABLE"
    assert result.status == "ABSTAINED"


def test_moalmanac_assertions_are_read_and_matched():
    from backend.python.compute.evidence_rag.sources import moalmanac_matches, moalmanac_passage, read_moalmanac_assertion
    assertion = {
        "assertion_id": 9, "deprecated": False, "disease": "Non-Small Cell Lung Cancer", "predictive_implication": "Guideline",
        "therapy_name": "Erlotinib", "therapy_resistance": 1, "therapy_sensitivity": "", "description": "Fictional.", "sources": [{"pmid": 123}],
        "features": [{"feature_type": "somatic_variant", "attributes": [{"gene": "EGFR", "protein_change": "p.T790M"}]}],
    }
    record = read_moalmanac_assertion(assertion)
    assert record["stance"] == AGAINST and record["alteration"] == "T790M"
    assert moalmanac_matches(record, "EGFR", "T790M") and not moalmanac_matches(record, "EGFR", "L858R") and not moalmanac_matches(record, "KRAS", "T790M")
    passage = moalmanac_passage(record, assertion)
    assert passage.evidence_id == "MOA:9" and passage.tier == 1 and passage.pmid == "123"
    two_features = {**assertion, "features": assertion["features"] * 2}
    assert read_moalmanac_assertion(two_features) is None
    prognostic = {**assertion, "therapy_resistance": "", "therapy_sensitivity": ""}
    assert read_moalmanac_assertion(prognostic) is None


def test_report_wording_is_searched_as_an_exact_profile():
    from backend.python.compute.evidence_rag.retrieval import civic_terms
    variant = build_plan(profile(somatic_mutations=["KRAS Exon 2 Mutation"]), None).variants[0]
    assert ("KRAS Exon 2 Mutation", False) in civic_terms(variant)
    assert civic_terms(variant)[-1] == ("KRAS", True)
    plain = build_plan(profile(), None).variants[0]
    assert civic_terms(plain) == [("EGFR L858R", False), ("EGFR", True)]


def test_general_tp53_resistance_evidence_does_not_block_chemotherapy():
    class Sources(FakeSources):
        def civic(self, term, gene_level=False):
            self.calls.append(("civic", term, gene_level))
            if gene_level:
                return [civic_passage("TP53 Mutation in Lung Non-small Cell Carcinoma. Therapy: Carboplatin. Resistant.", AGAINST, "Carboplatin", "5")]
            return []

    sources = Sources(pubmed=[
        pubmed_passage("11111111", "Carboplatin improved response in non-small cell lung cancer with TP53 mutation in this fictional trial of many patients."),
        pubmed_passage("22222222", "Carboplatin extended survival in non-small cell lung cancer with TP53 mutation in another fictional trial here."),
    ])
    answer = GroundedAnswer(recommendation="Carboplatin", claims=[GroundedClaim(
        statement="Carboplatin improved response in non-small cell lung cancer.", evidence_ids=["PMID:11111111"],
        quote="Carboplatin improved response in non-small cell lung cancer",
    )])
    result = EvidencePipeline(sources=sources, generate=scripted(answer), provider="fake", model="fake").run(profile(somatic_mutations=["TP53 R175H"]))
    assert result.recommendation.abstain_reason != "REJECTED_KNOWN_RESISTANCE"
    assert result.status == "RECOMMENDED"


# Why evidence is against a drug, and the two rules for resistance mutations the sources do not fully cover.

def _moa(resistance, sensitivity):
    return {
        "assertion_id": 7, "deprecated": False, "disease": "Chronic Myelogenous Leukemia", "predictive_implication": "Guideline",
        "therapy_name": "Nilotinib", "therapy_resistance": resistance, "therapy_sensitivity": sensitivity,
        "features": [{"feature_type": "somatic_variant", "attributes": [{"gene": "ABL1", "protein_change": "p.F359V"}]}],
    }


def test_moalmanac_resistance_and_no_sensitivity_are_told_apart_but_both_count_against():
    from backend.python.compute.evidence_rag.sources import read_moalmanac_assertion
    from backend.python.compute.evidence_rag.schemas import NO_BENEFIT, RESISTANCE
    resistant, no_benefit = read_moalmanac_assertion(_moa(1, "")), read_moalmanac_assertion(_moa("", 0))
    assert resistant["stance"] == no_benefit["stance"] == AGAINST
    assert resistant["against_kind"] == RESISTANCE and no_benefit["against_kind"] == NO_BENEFIT


def test_civic_against_kinds():
    from backend.python.compute.evidence_rag.sources import _civic_against_kind
    assert _civic_against_kind("SUPPORTS", "RESISTANCE") == "resistance"
    assert _civic_against_kind("SUPPORTS", "ADVERSE_RESPONSE") == "adverse"
    assert _civic_against_kind("DOES_NOT_SUPPORT", "SENSITIVITYRESPONSE") == "no_benefit"
    assert _civic_against_kind("SUPPORTS", "SENSITIVITYRESPONSE") is None


def _resistant(drug, number, kind="resistance", disease="Lung Non-small Cell Carcinoma"):
    passage = civic_passage(RESISTANT_TEXT.replace("Gefitinib", drug), AGAINST, drug, number, disease=disease)
    passage.against_kind = kind
    return passage


def test_a_known_resistance_mutation_stops_a_drug_with_no_evidence_for_it():
    from backend.python.compute.evidence_rag.resistance import Record, check_unsupported
    plan = build_plan(profile(), None)
    known = Record(_resistant("Gefitinib", "2"), True)
    assert [f.drug for f in check_unsupported(["erlotinib"], [known], plan)] == ["erlotinib"]
    support = Record(civic_passage(therapy="Erlotinib", number="3"), True)
    assert check_unsupported(["erlotinib"], [known, support], plan) == []
    general_support = Record(civic_passage(therapy="Erlotinib", number="3"), False)
    assert check_unsupported(["erlotinib"], [known, general_support], plan), "evidence about the gene in general is not enough"


def test_the_known_resistance_rule_needs_real_resistance_in_this_disease():
    from backend.python.compute.evidence_rag.resistance import Record, check_unsupported
    plan = build_plan(profile(), None)
    assert check_unsupported(["erlotinib"], [Record(_resistant("Gefitinib", "2", kind="no_benefit"), True)], plan) == []
    assert check_unsupported(["erlotinib"], [Record(_resistant("Gefitinib", "2", disease="Melanoma"), True)], plan) == []
    assert check_unsupported(["erlotinib"], [Record(_resistant("Gefitinib", "2"), False)], plan) == []
    weak = _resistant("Gefitinib", "2")
    weak.tier = 3
    assert check_unsupported(["erlotinib"], [Record(weak, True)], plan) == []


def test_an_unrecorded_point_mutation_stops_a_drug_aimed_at_its_gene():
    from backend.python.compute.evidence_rag.resistance import check_unrecorded
    about_egfr = pubmed_passage(text="Osimertinib is active in EGFR-mutant lung cancer in this fictional study.")
    about_kras = pubmed_passage(text="Osimertinib was given with a KRAS inhibitor in this fictional study.")
    assert [f.variant for f in check_unrecorded(["osimertinib"], {"EGFR L858R": False}, [about_egfr])] == ["EGFR L858R"]
    assert check_unrecorded(["osimertinib"], {"EGFR L858R": True}, [about_egfr]) == []
    assert check_unrecorded(["osimertinib"], {"EGFR Fusion": False}, [about_egfr]) == []
    assert check_unrecorded(["osimertinib"], {"EGFR L858R": False}, [about_kras]) == []


def test_pipeline_abstains_on_a_drug_without_evidence_for_a_known_resistance_mutation():
    paper = "Erlotinib improved progression-free survival to 18.9 months in patients with EGFR L858R non-small cell lung cancer."
    answer = GroundedAnswer(recommendation="Erlotinib", claims=[GroundedClaim(
        statement="Erlotinib improved progression-free survival to 18.9 months.", evidence_ids=["PMID:12345678"],
        quote="Erlotinib improved progression-free survival to 18.9 months")])
    result, _, _ = run(answer, civic=[civic_passage(), _resistant("Gefitinib", "2")], pubmed=[pubmed_passage(text=paper)])
    assert result.verification.passed
    assert result.recommendation.abstain_reason == "REJECTED_RESISTANCE_MUTATION_UNSUPPORTED"
    assert result.recommendation.rejected_recommendation == "Erlotinib"


def test_resistance_lookups_read_profiles_that_add_only_a_fusion():
    from backend.python.compute.evidence_rag.sources import _profile_matches
    assert _profile_matches("BCR::ABL1 Fusion AND ABL1 T315I", "ABL1 T315I", False, with_fusion=True)
    assert not _profile_matches("BCR::ABL1 Fusion AND ABL1 T315I", "ABL1 T315I", False)
    assert not _profile_matches("BCR::ABL1 Fusion AND ABL1 L248R AND ABL1 F359I", "ABL1 F359I", False, with_fusion=True)
    assert not _profile_matches("EGFR L858R AND EGFR T790M", "EGFR T790M", False, with_fusion=True)
    assert not _profile_matches("BCR::ABL1 Fusion AND ABL1 T315I", "ABL1", True, with_fusion=True)


def test_a_label_missing_from_openfda_is_read_from_dailymed(tmp_path):
    from backend.python.compute.evidence_rag.sources import EvidenceSources
    listing = json.dumps({"data": [
        {"setid": "combo", "title": "AKEEGA (niraparib and abiraterone acetate) tablet", "published_date": "Jan 02, 2026"},
        {"setid": "abc", "title": "TAGRISSO (osimertinib) tablet [AstraZeneca]", "published_date": "Jan 01, 2026"},
    ]})
    xml = ('<document xmlns="urn:hl7-org:v3"><component><section><code code="34067-9"/>'
           '<text>TAGRISSO is indicated for EGFR exon 19 deletions or exon 21 L858R NSCLC.</text></section></component></document>')

    def fetch(url, data=None, polite_ncbi=False, not_found_ok=False):
        if "api.fda.gov" in url:
            return ""
        return listing if "spls.json" in url else xml

    sources = EvidenceSources(cache_dir=tmp_path)
    sources._fetch = fetch
    passage = sources.fda_label("osimertinib")
    assert passage.evidence_id == "FDA:abc" and passage.title == "FDA label: TAGRISSO (osimertinib)"
    assert "L858R" in passage.text and passage.source == "fda_label"


ALK_TEXT = "ALK Fusion in Lung Non-small Cell Carcinoma. Therapy: Crizotinib. Crizotinib improved response rates to 74 percent in patients with ALK rearranged tumors."
ALK_QUOTE = "Crizotinib improved response rates to 74 percent"


def _alk_run(variant, cancer="Non-Small Cell Lung Cancer"):
    sources = FakeSources(civic=[civic_passage(text=ALK_TEXT, therapy="Crizotinib")])
    answer = GroundedAnswer(
        recommendation="Crizotinib",
        claims=[GroundedClaim(statement="Crizotinib improved response rates to 74 percent.", evidence_ids=["CIVIC:EID1"], quote=ALK_QUOTE)],
    )
    pipeline = EvidencePipeline(sources=sources, generate=scripted(answer), provider="fake", model="fake")
    return pipeline.run(profile(somatic_mutations=[variant], cancer_type=cancer))


def test_gene_only_mutation_in_a_fusion_driver_gene_is_not_treated_as_a_fusion():
    # "ALK mutation" may be a point mutation, which can cause resistance to crizotinib, not the rearrangement it treats.
    result = _alk_run("ALK mutation")
    assert result.status == "ABSTAINED"
    assert result.recommendation.abstain_reason == "REJECTED_VARIANT_TYPE_UNCLEAR"
    assert result.recommendation.rejected_recommendation == "Crizotinib"


def test_a_stated_fusion_in_a_fusion_driver_gene_is_still_recommended():
    for variant in ("ALK fusion", "EML4-ALK fusion", "ALK rearrangement", "ALK positive"):
        result = _alk_run(variant)
        assert result.recommendation.abstain_reason != "REJECTED_VARIANT_TYPE_UNCLEAR", variant


def test_ret_mutation_in_thyroid_cancer_is_not_held_back_by_the_fusion_rule():
    from backend.python.compute.evidence_rag.resistance import check_unclear_variant_type
    passage = civic_passage(text="RET Mutation in Medullary Thyroid Carcinoma. Therapy: Selpercatinib.", therapy="Selpercatinib", disease="Thyroid Gland Medullary Carcinoma")
    thyroid = build_plan(profile(somatic_mutations=["RET mutation"], cancer_type="Medullary thyroid cancer"), None)
    lung = build_plan(profile(somatic_mutations=["RET mutation"]), None)
    assert check_unclear_variant_type(["selpercatinib"], thyroid, [passage]) == []
    assert [f.gene for f in check_unclear_variant_type(["selpercatinib"], lung, [passage])] == ["RET"]


def test_reasoning_models_get_a_larger_token_budget(monkeypatch):
    from backend.python.compute.clinical_evidence.evidence_agent import ollama_budget
    monkeypatch.delenv("PERSEPHONE_OLLAMA_MAX_TOKENS", raising=False)
    monkeypatch.delenv("PERSEPHONE_OLLAMA_CONTEXT", raising=False)
    assert ollama_budget("llama3:8b") == (2000, 8192)
    assert ollama_budget("gpt-oss:20b") == (6000, 16384)
    monkeypatch.setenv("PERSEPHONE_OLLAMA_MAX_TOKENS", "3000")
    assert ollama_budget("gpt-oss:20b")[0] == 3000


class InteractionSources(FakeSources):
    def __init__(self, interactions=None, **kwargs):
        super().__init__(**kwargs)
        self.interactions = interactions

    def fda_interactions(self, drug):
        self._check("fda_interactions", drug)
        return self.interactions


def _run_with_medications(medications, interactions):
    sources = InteractionSources(interactions=interactions, civic=[civic_passage()])
    pipeline = EvidencePipeline(sources=sources, generate=scripted(good_answer()), provider="fake", model="fake")
    return pipeline.run(profile(current_medications=medications))


def test_label_interaction_with_a_current_medication_asks_for_sign_off():
    text = "7.1 Strong CYP3A Inducers: avoid coadministration. Concomitant use with rifampin decreased osimertinib exposure by 78%."
    result = _run_with_medications(["Rifampin 600 mg daily"], text)
    assert result.status == "RECOMMENDED"
    assert result.recommendation.requires_oncologist_override
    assert "rifampin" in (result.recommendation.override_reason or "").lower()


def test_no_interaction_named_means_no_flag_and_nothing_is_blocked():
    result = _run_with_medications(["Metformin"], "7.1 Strong CYP3A Inducers: avoid coadministration.")
    assert result.status == "RECOMMENDED"
    assert "metformin" not in (result.recommendation.override_reason or "").lower()


def test_unreadable_interaction_section_is_reported_not_assumed():
    sources = InteractionSources(civic=[civic_passage()], fail=("fda_interactions",))
    pipeline = EvidencePipeline(sources=sources, generate=scripted(good_answer()), provider="fake", model="fake")
    result = pipeline.run(profile(current_medications=["Rifampin"]))
    assert result.status == "RECOMMENDED"
    assert any("could not be read" in note for note in result.recommendation.safety_notes)


def test_parse_fda_interactions_reads_only_the_drugs_own_label():
    from backend.python.compute.evidence_rag.sources import parse_fda_interactions
    results = [
        {"openfda": {"generic_name": ["OTHER DRUG AND OSIMERTINIB"]}, "drug_interactions": ["combination product"]},
        {"openfda": {"generic_name": ["OSIMERTINIB"]}, "drug_interactions": ["7 DRUG INTERACTIONS  Strong CYP3A inducers."]},
    ]
    assert parse_fda_interactions(results, "osimertinib") == "7 DRUG INTERACTIONS Strong CYP3A inducers."
    assert parse_fda_interactions(results, "gefitinib") is None


def test_interaction_section_missing_from_openfda_is_read_from_dailymed(tmp_path):
    from backend.python.compute.evidence_rag.sources import EvidenceSources
    listing = json.dumps({"data": [{"setid": "abc", "title": "TAGRISSO (osimertinib) tablet", "published_date": "Jan 01, 2026"}]})
    xml = ('<document xmlns="urn:hl7-org:v3"><component><section><code code="34067-9"/><text>Indications text.</text></section>'
           '<section><code code="34073-7"/><text>Strong CYP3A inducers: avoid concomitant use, for example rifampin.</text></section>'
           '</component></document>')

    def fetch(url, data=None, polite_ncbi=False, not_found_ok=False):
        if "api.fda.gov" in url:
            return ""
        return listing if "spls.json" in url else xml

    sources = EvidenceSources(cache_dir=tmp_path)
    sources._fetch = fetch
    text = sources.fda_interactions("osimertinib")
    assert "rifampin" in text and "Indications" not in text
    assert sources.fda_label("osimertinib").text == "Indications text."


def _shortlist_prompt(monkeypatch, enabled, passages):
    if enabled:
        monkeypatch.setenv("PERSEPHONE_SHORTLIST", "1")
    else:
        monkeypatch.delenv("PERSEPHONE_SHORTLIST", raising=False)
    generate = scripted(good_answer())
    result = EvidencePipeline(sources=FakeSources(civic=passages), generate=generate, provider="fake", model="fake").run(profile())
    return generate.prompts[0], result


def test_shortlist_is_off_by_default(monkeypatch):
    prompt, _ = _shortlist_prompt(monkeypatch, False, [civic_passage()])
    assert "SHORTLIST" not in prompt


def test_shortlist_ranks_supported_drugs_and_leaves_out_contested_ones(monkeypatch):
    tier2 = civic_passage(text=SENSITIVE_TEXT.replace("Osimertinib", "Afatinib"), therapy="Afatinib", number="2").model_copy(update={"tier": 2})
    against = civic_passage(text=RESISTANT_TEXT, stance=AGAINST, therapy="Gefitinib", number="3")
    gefitinib_for = civic_passage(text=SENSITIVE_TEXT.replace("Osimertinib", "Gefitinib"), therapy="Gefitinib", number="4")
    prompt, result = _shortlist_prompt(monkeypatch, True, [civic_passage(), tier2, against, gefitinib_for])
    shortlist = prompt.split("SHORTLIST:")[1]
    assert shortlist.index("Osimertinib (tier 1") < shortlist.index("Afatinib (tier 2")
    assert "Gefitinib (tier" not in shortlist
    assert result.status == "RECOMMENDED"
    assert any("shortlist" in note for note in result.recommendation.safety_notes)


def test_label_naming_a_drug_class_flags_a_medication_in_that_class():
    text = "7 DRUG INTERACTIONS 7.1 Strong CYP3A Inducers: avoid concomitant use. 7.2 P-gp inhibitors may increase exposure."
    result = _run_with_medications(["Carbamazepine 200 mg twice daily"], text)
    assert result.recommendation.requires_oncologist_override
    assert "strong CYP3A inducers" in (result.recommendation.override_reason or "")
    moderate = _run_with_medications(["Verapamil"], "Moderate CYP3A inhibitors: monitor. P-gp inhibitors may increase exposure.")
    assert "verapamil" in (moderate.recommendation.override_reason or "").lower()
    unrelated = _run_with_medications(["Metformin"], text)
    assert "metformin" not in (unrelated.recommendation.override_reason or "").lower()


def test_cellgemma_hypotheses_are_shown_after_the_gate_and_never_change_it(tmp_path):
    """A cached CellGemma prediction for the rejected drug is attached as a labelled hypothesis; the outcome, the
    evidence and the gate are identical with and without it."""
    from backend.python.compute.cell_response import cellgemma as CG

    against = civic_passage(RESISTANT_TEXT, AGAINST, "Gefitinib", "2")
    kwargs = dict(civic=[civic_passage(), against], pubmed=[pubmed_passage(text=GEFITINIB_PAPER)])
    empty = tmp_path / "none.jsonl"
    with patch.object(CG, "CACHE", empty), patch.object(CG.hypotheses_for, "__defaults__", (empty, 15, tmp_path / "no_check.json")):
        without, _, _ = run(RESISTANT_DRUG_ANSWER, **kwargs)
    cache = tmp_path / "predictions.jsonl"
    CG.append(CG.Prediction(task="test", decoder="tahoe", perturbation="Drug name: Gefitinib\nDrug SMILES: C\nConcentration: 0.5 uM",
                            cell="PC-9", input_kind="pseudobulk", seed=1, prompt_sha256="x", text="+MET +AXL -MKI67", up=["MET", "AXL"],
                            down=["MKI67"], new_tokens=3, seconds=1.0, precision="nf4"), cache)
    with patch.object(CG.hypotheses_for, "__defaults__", (cache, 15, tmp_path / "no_check.json")):
        with_cache, _, _ = run(RESISTANT_DRUG_ANSWER, **kwargs)
    assert without.model_hypotheses == []
    assert len(with_cache.model_hypotheses) == 1
    h = with_cache.model_hypotheses[0]
    assert h["drug"] == "gefitinib" and h["upregulated"] == ["MET", "AXL"]
    assert h["label"] == CG.LABEL and h["counts_as_evidence"] is False
    assert with_cache.status == without.status == "ABSTAINED"
    assert with_cache.recommendation.abstain_reason == without.recommendation.abstain_reason == "REJECTED_KNOWN_RESISTANCE"
    assert [p.evidence_id for p in with_cache.evidence] == [p.evidence_id for p in without.evidence]
    assert all("CellGemma" not in p.title for p in with_cache.evidence)
