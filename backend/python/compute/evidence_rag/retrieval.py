"""
backend/python/compute/evidence_rag/retrieval.py

Turns a patient profile into search terms, and ranks what comes back. Ranking is BM25 plus source
strength and disease match, with no embeddings. It is deterministic, so a run can be repeated exactly.
"""

from __future__ import annotations

import math
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from backend.python.compute.clinical_evidence.drug_normalizer import find_drugs, recommended
from backend.python.compute.clinical_evidence.safety_gate import FAILURE_WORDS
from backend.python.compute.clinical_evidence.schemas import PatientClinicalProfile
from backend.python.compute.clinical_evidence.variant_parser import HRD, MSI, PRESENT, parse_profile_variants
from backend.python.compute.evidence_rag.schemas import AGAINST, SUPPORTS, Passage

BM25_K1 = 1.5
BM25_B = 0.75
SOURCE_QUOTAS = {"civic": 4, "moalmanac": 3, "fda_label": 2, "pubmed": 4, "clinicaltrials": 1}
STRUCTURED_SOURCES = ("civic", "moalmanac")
MAX_PASSAGES = 10
SNIPPET_CHARS = 1100
PUBMED_TOP_FILTER = (
    '(randomized controlled trial[pt] OR meta-analysis[pt] OR practice guideline[pt] '
    'OR systematic review[pt] OR clinical trial, phase iii[pt] OR clinical trial, phase ii[pt])'
)

PUBMED_RESISTANCE_TERMS = '(resistance[tiab] OR resistant[tiab] OR "lack of benefit"[tiab] OR "poor response"[tiab] OR "no benefit"[tiab])'

DISEASES: Dict[str, Tuple[str, ...]] = {
    "ovarian cancer": ("ovarian", "ovary", "fallopian", "peritoneal"),
    "non-small cell lung cancer": ("lung", "nsclc"),
    "small cell lung cancer": ("small cell lung", "sclc"),
    "colorectal cancer": ("colorectal", "colon", "rectal", "crc"),
    "breast cancer": ("breast",),
    "melanoma": ("melanoma",),
    "prostate cancer": ("prostate", "prostatic"),
    "pancreatic cancer": ("pancreatic", "pancreas"),
    "gastric cancer": ("gastric", "stomach", "gastroesophageal"),
    "glioma": ("glioblastoma", "glioma", "gbm", "astrocytoma"),
    "urothelial carcinoma": ("bladder", "urothelial"),
    "renal cell carcinoma": ("renal", "kidney"),
    "thyroid cancer": ("thyroid",),
    "head and neck cancer": ("head and neck", "hnscc", "oropharyngeal"),
    "endometrial cancer": ("endometrial", "uterine", "uterus"),
    "cholangiocarcinoma": ("cholangiocarcinoma", "biliary"),
    "hepatocellular carcinoma": ("hepatocellular", "liver"),
    "leukemia": ("leukemia", "aml", "cml"),
    "lymphoma": ("lymphoma",),
    "multiple myeloma": ("myeloma",),
    "gastrointestinal stromal tumor": ("gastrointestinal stromal", "gist"),
}
# Phase B (research/preregistration/evidence_phase_b.md): subtypes that sources file under a broader name, and
# diseases the table above lacked. All phase B changes are off unless PERSEPHONE_PHASE_B=1.
PHASE_B_DISEASES: Dict[str, Tuple[str, ...]] = {
    "glioma": ("glioblastoma", "glioma", "gbm", "astrocytoma", "oligodendroglioma", "oligoastrocytoma"),
    "myelodysplastic syndrome": ("myelodysplastic", "myelodysplasia", "mds"),
    "liposarcoma": ("liposarcoma", "lipsarcoma"),
    "inflammatory myofibroblastic tumor": ("inflammatory myofibroblastic",),
    "systemic mastocytosis": ("mastocytosis",),
    "solid tumor": ("solid tumor", "solid tumors", "solid tumour", "solid tumours"),
}
# Diseases sources use for tumor-agnostic evidence, which applies to any solid tumor.
TUMOR_AGNOSTIC = ("solid tumor", "solid tumors", "cancer", "pan-cancer", "any solid tumor", "advanced solid tumor")
BLOOD_CANCER_WORDS = ("leukemia", "lymphoma", "myeloma", "myelodysplastic", "myelodysplasia", "mastocytosis", "myeloproliferative", "aml", "cml", "mds")


def phase_b() -> bool:
    """Off by default: on its one test, phase B's gain in appropriate answers did not clear zero (see evidence_phase_b.md).
    PERSEPHONE_PHASE_B=1 turns it on."""
    return os.getenv("PERSEPHONE_PHASE_B", "0") == "1"


def shortlist_enabled() -> bool:
    """Off by default: the shortlist step was built after every held-out set had been looked at, so it has no test
    yet. PERSEPHONE_SHORTLIST=1 turns it on, for a future preregistered test on unseen cases."""
    return os.getenv("PERSEPHONE_SHORTLIST", "0") == "1"


def disease_table() -> Dict[str, Tuple[str, ...]]:
    return {**DISEASES, **PHASE_B_DISEASES} if phase_b() else DISEASES


AMINO_ACIDS = {
    "Ala": "A", "Arg": "R", "Asn": "N", "Asp": "D", "Cys": "C", "Gln": "Q", "Glu": "E", "Gly": "G", "His": "H", "Ile": "I",
    "Leu": "L", "Lys": "K", "Met": "M", "Phe": "F", "Pro": "P", "Ser": "S", "Thr": "T", "Trp": "W", "Tyr": "Y", "Val": "V",
}
# The parser's names for alterations, as sources write them. None means search at gene level.
ALTERATION_NAMES: Dict[str, Optional[str]] = {
    "EXON19DEL": "Exon 19 Deletion",
    "EXON20INS": "Exon 20 Insertion",
    "EXON14SKIP": "Exon 14 Skipping",
    "AMPLIFICATION": "Amplification",
    "FUSION": "Fusion",
    "MUTATION": None,
    "LOSS": None,
    "HYPERMETHYLATION": None,
}
GENE_NAMES: Dict[str, Tuple[str, ...]] = {
    "BRCA1": ("BRCA1", "BRCA1/2", "BRCA"),
    "BRCA2": ("BRCA2", "BRCA1/2", "BRCA"),
    "ERBB2": ("ERBB2", "HER2"),
    MSI: ("microsatellite instability", "MSI-H", "MSI", "mismatch repair"),
    HRD: ("homologous recombination deficiency", "HRD"),
}
# Common in tumors but rarely a treatment target, so they should not use up the search slots.
RARELY_TARGETED_GENES = ("TP53", "APC")
THREE_LETTER_CHANGE = re.compile(r"p\.([A-Z][a-z]{2}\d+[A-Z][a-z]{2})")
STOPWORDS = frozenset("a an and are as at be by for from has have in is it of on or that the this to was were which with".split())


@dataclass
class NormalizedVariant:
    gene: str
    alteration: Optional[str]
    raw: str


@dataclass
class SearchPlan:
    disease: str
    disease_terms: Tuple[str, ...]
    variants: List[NormalizedVariant] = field(default_factory=list)
    drugs: List[str] = field(default_factory=list)
    prior_failure: bool = False

    @property
    def genes(self) -> List[str]:
        return [v.gene for v in self.variants]

    @property
    def target_genes(self) -> List[str]:
        return [gene for gene in self.genes if gene not in RARELY_TARGETED_GENES]

    @property
    def query_terms(self) -> List[str]:
        terms = [self.disease, *self.genes, *self.drugs]
        terms.extend(v.alteration for v in self.variants if v.alteration)
        return tokenize(" ".join(terms))


def tokenize(text: str) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9]+(?:[-.][a-z0-9]+)*", text.lower()) if t not in STOPWORDS]


def _word_in(term: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])", text.lower()) is not None


def disease_of(cancer_type: str) -> Tuple[str, Tuple[str, ...]]:
    """Main search name and synonyms for a diagnosis. An unlisted diagnosis is searched as written."""
    text = cancer_type or ""
    if _word_in("sclc", text) or (_word_in("small cell", text) and not re.search(r"non[- ]small", text, re.IGNORECASE)):
        return "small cell lung cancer", DISEASES["small cell lung cancer"]
    for name, synonyms in disease_table().items():
        if any(_word_in(s, text) for s in synonyms):
            return name, synonyms
    words = tuple(w for w in tokenize(text) if w not in ("cancer", "carcinoma", "tumor", "tumour", "stage"))
    return text.strip(), words


def short_alteration(alteration: Optional[str]) -> Optional[str]:
    """p.Leu858Arg or p.L858R becomes L858R. Coding-level changes have no protein form to search, so return None."""
    if not alteration:
        return None
    text = alteration.strip()
    if text.lower().startswith("c."):
        return None
    if text.upper() in ALTERATION_NAMES:
        return ALTERATION_NAMES[text.upper()]
    text = re.sub(r"^p\.", "", text)
    three_letter = re.fullmatch(r"([A-Z][a-z]{2})(\d+)([A-Z][a-z]{2})", text)
    if three_letter and three_letter.group(1) in AMINO_ACIDS and three_letter.group(3) in AMINO_ACIDS:
        return f"{AMINO_ACIDS[three_letter.group(1)]}{three_letter.group(2)}{AMINO_ACIDS[three_letter.group(3)]}"
    return text


def build_plan(profile: PatientClinicalProfile, focus: Optional[str]) -> SearchPlan:
    disease, synonyms = disease_of(profile.cancer_type)
    variants: List[NormalizedVariant] = []
    seen = set()
    for finding in parse_profile_variants(profile.somatic_mutations, profile.germline_variants):
        key = (finding.gene, finding.alteration)
        # A wild-type or uncertain result is not something to treat.
        if finding.status != PRESENT or not finding.actionable or key in seen:
            continue
        seen.add(key)
        written = THREE_LETTER_CHANGE.search(finding.raw)
        alteration = finding.alteration or (written.group(0) if written else None)
        variants.append(NormalizedVariant(finding.gene, short_alteration(alteration), finding.raw))
    variants.sort(key=lambda v: v.gene in RARELY_TARGETED_GENES)

    drugs: List[str] = []
    for mention in recommended(find_drugs(focus or "")):
        if mention.ingredient and mention.ingredient not in drugs:
            drugs.append(mention.ingredient)
    return SearchPlan(
        disease=disease,
        disease_terms=synonyms,
        variants=variants[:4],
        drugs=drugs,
        prior_failure=any(FAILURE_WORDS.search(t) for t in profile.prior_therapies),
    )


def civic_terms(variant: NormalizedVariant) -> List[Tuple[str, bool]]:
    """CIViC search terms as (term, is gene level), most exact first."""
    if variant.gene == MSI:
        return [("MSI High", False)]
    if variant.gene == HRD:
        return []
    terms: List[Tuple[str, bool]] = []
    if variant.alteration:
        terms.append((f"{variant.gene} {variant.alteration}", False))
    # The report's own wording can be a CIViC profile the parser has no alteration for, such as "AR AR-V7".
    if variant.raw.strip().lower() not in {term.lower() for term, _ in terms} and variant.raw.strip().lower() != variant.gene.lower():
        terms.append((variant.raw.strip(), False))
    terms.append((variant.gene, True))
    return terms


def gene_names(gene: str) -> Tuple[str, ...]:
    """Ways sources write a gene or biomarker. Abstracts often say BRCA1/2, BRCA or HER2."""
    return GENE_NAMES.get(gene, (gene,))


def _pubmed_gene(gene: str) -> str:
    return "(" + " OR ".join(f'"{name}"[tiab]' for name in gene_names(gene)) + ")"


def pubmed_queries(plan: SearchPlan, round_number: int) -> List[str]:
    """Round 0 is narrow and high quality. Rounds 1 and 2 are the fixed follow-ups, each broader than the last."""
    disease = f'"{plan.disease}"[tiab]'
    queries: List[str] = []
    if round_number == 0:
        for variant in plan.variants[:3]:
            exact = f' AND "{variant.alteration}"[tiab]' if variant.alteration else ""
            queries.append(f'{_pubmed_gene(variant.gene)}{exact} AND {disease} AND {PUBMED_TOP_FILTER}')
        for drug in plan.drugs[:2]:
            queries.append(f'"{drug}"[tiab] AND {disease} AND {PUBMED_TOP_FILTER}')
            # Evidence that this alteration works against the drug the question is about, in any study type.
            for variant in plan.variants[:2]:
                queries.append(f'{_pubmed_gene(variant.gene)} AND "{drug}"[tiab] AND {disease} AND {PUBMED_RESISTANCE_TERMS}')
        if not queries:
            queries.append(f'{disease} AND systemic therapy[tiab] AND {PUBMED_TOP_FILTER}')
    elif round_number == 1:
        for variant in plan.variants[:3]:
            queries.append(f'{_pubmed_gene(variant.gene)} AND {disease} AND (therapy[tiab] OR treatment[tiab])')
        if not queries:
            queries.append(f'{disease} AND (guideline[tiab] OR standard of care[tiab]) AND treatment[tiab]')
    else:
        for variant in plan.variants[:2]:
            queries.append(f'{_pubmed_gene(variant.gene)} AND (targeted therapy[tiab] OR inhibitor[tiab]) AND {PUBMED_TOP_FILTER}')
            if plan.prior_failure:
                queries.append(f'{_pubmed_gene(variant.gene)} AND {disease} AND (resistance[tiab] OR progression[tiab])')
        if not queries:
            queries.append(f'{disease} AND treatment[tiab]')
    return queries


def conflict_queries(plan: SearchPlan, drugs: Iterable[str]) -> List[str]:
    disease = f'"{plan.disease}"[tiab]'
    return [f'"{drug}"[tiab] AND {disease} AND (resistance[tiab] OR efficacy[tiab]) AND {PUBMED_TOP_FILTER}' for drug in drugs]


def matches_disease(passage: Passage, plan: SearchPlan) -> bool:
    text = passage.disease or f"{passage.title} {passage.text}"
    if any(_word_in(term, text) for term in plan.disease_terms):
        return True
    # Tumor-agnostic evidence applies to any solid tumor, but not to blood cancers.
    if phase_b() and passage.disease and passage.disease.strip().lower() in TUMOR_AGNOSTIC:
        return not any(_word_in(word, plan.disease) for word in BLOOD_CANCER_WORDS)
    return False


def matches_gene(passage: Passage, plan: SearchPlan) -> bool:
    text = f"{passage.title} {passage.text}"
    return any(_word_in(name, text) for gene in plan.genes for name in gene_names(gene))


def matches_variant(passage: Passage, plan: SearchPlan) -> bool:
    text = f"{passage.title} {passage.text}"
    return any(v.alteration and _word_in(v.alteration, text) for v in plan.variants)


def matches_target_gene(passage: Passage, plan: SearchPlan) -> bool:
    text = f"{passage.title} {passage.text}"
    return any(_word_in(name, text) for gene in plan.target_genes for name in gene_names(gene))


def mentions_focus_drug(passage: Passage, plan: SearchPlan) -> bool:
    text = f"{passage.title} {passage.text}"
    return any(_word_in(drug, text) for drug in plan.drugs)


def find_conflicts(passages: Sequence[Passage], plan: SearchPlan) -> Dict[str, Tuple[List[str], List[str]]]:
    """Therapies with evidence both ways in this patient's disease and genes, as {therapy: (for, against)}."""
    table: Dict[str, Tuple[List[str], List[str]]] = {}
    for passage in passages:
        if passage.source not in STRUCTURED_SOURCES or not matches_disease(passage, plan):
            continue
        for therapy in passage.therapies:
            supporting, opposing = table.setdefault(therapy, ([], []))
            if passage.stance == SUPPORTS:
                supporting.append(passage.evidence_id)
            elif passage.stance == AGAINST:
                opposing.append(passage.evidence_id)
    return {t: pair for t, pair in table.items() if pair[0] and pair[1]}


def is_sufficient(passages: Sequence[Passage], plan: SearchPlan) -> bool:
    """Enough to ask a model: one strong direct source, or two published trials on this disease and gene."""
    gene_ok = (lambda p: matches_gene(p, plan)) if plan.genes else (lambda p: True)
    relevant = [p for p in passages if matches_disease(p, plan) and gene_ok(p)]
    if any(p.tier == 1 and p.stance == SUPPORTS and p.source in STRUCTURED_SOURCES for p in relevant):
        return True
    return sum(1 for p in relevant if p.source == "pubmed" and p.tier <= 2) >= 2


def _bm25_scores(query: Sequence[str], documents: Sequence[List[str]]) -> List[float]:
    count = len(documents)
    if not count:
        return []
    average_length = sum(len(d) for d in documents) / count or 1.0
    frequency = Counter(term for doc in documents for term in set(doc))
    scores = []
    for doc in documents:
        counts = Counter(doc)
        score = 0.0
        for term in set(query):
            if term in counts:
                idf = math.log(1 + (count - frequency[term] + 0.5) / (frequency[term] + 0.5))
                top = counts[term] * (BM25_K1 + 1)
                score += idf * top / (counts[term] + BM25_K1 * (1 - BM25_B + BM25_B * len(doc) / average_length))
        scores.append(score)
    return scores


def rank_passages(passages: Sequence[Passage], plan: SearchPlan) -> List[Passage]:
    unique = list({p.evidence_id: p for p in passages}.values())
    documents = [tokenize(f"{p.title} {p.text}") for p in unique]
    scores = _bm25_scores(plan.query_terms, documents)

    def weight(pair: Tuple[Passage, float]) -> Tuple[float, str]:
        passage, score = pair
        total = score + (4 - passage.tier) * 2.0
        total += 6.0 if matches_disease(passage, plan) else -6.0
        total += 3.0 if matches_variant(passage, plan) else 0.0
        total += 2.0 if matches_gene(passage, plan) else 0.0
        # Direct evidence on this drug and this alteration, for or against, should reach the model.
        total += 4.0 if matches_gene(passage, plan) and mentions_focus_drug(passage, plan) else 0.0
        return (-total, passage.evidence_id)

    return [p for p, _ in sorted(zip(unique, scores), key=weight)]


def select_passages(ranked: Sequence[Passage], plan: SearchPlan) -> List[Passage]:
    """Best passages within per-source limits, keeping contrary evidence on drugs in play so the model sees both sides."""
    taken: Counter = Counter()
    chosen: List[Passage] = []
    in_play = {d.lower() for d in plan.drugs}
    in_play |= {t.lower() for p in ranked[:MAX_PASSAGES] if p.stance == SUPPORTS for t in p.therapies}
    against = [p for p in ranked if p.stance == AGAINST and matches_disease(p, plan) and in_play & {t.lower() for t in p.therapies}][:1]
    for passage in [*against, *ranked]:
        if passage in chosen or taken[passage.source] >= SOURCE_QUOTAS.get(passage.source, 1):
            continue
        chosen.append(passage)
        taken[passage.source] += 1
        if len(chosen) >= MAX_PASSAGES:
            break
    return chosen


def snippet(passage: Passage, plan: SearchPlan, limit: int = SNIPPET_CHARS) -> str:
    """The sentences most relevant to this patient, in their original order, for showing to the model."""
    if len(passage.text) <= limit:
        return passage.text
    sentences = re.split(r"(?<=[.;:])\s+", passage.text)
    terms = set(plan.query_terms)
    scored = sorted(range(len(sentences)), key=lambda i: (-len(terms & set(tokenize(sentences[i]))), i))
    keep = set()
    used = 0
    for index in scored:
        if used + len(sentences[index]) > limit:
            continue
        keep.add(index)
        used += len(sentences[index]) + 1
    return " ".join(sentences[i] for i in sorted(keep)) or passage.text[:limit]
