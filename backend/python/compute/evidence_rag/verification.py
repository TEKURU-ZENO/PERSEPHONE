"""
backend/python/compute/evidence_rag/verification.py

Checks a model's answer against the text it was given. This shows that each claim's words and numbers
are in the cited source. It does not prove the source means what the claim says, so a quote taken out of
context can still pass, and that is why a clinician still reviews the result.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Sequence, Set

from backend.python.compute.clinical_evidence.drug_normalizer import find_drugs, recommended, unrecognised_drug_names
from backend.python.compute.evidence_rag import entailment
from backend.python.compute.evidence_rag.retrieval import SearchPlan, matches_disease, matches_gene, matches_target_gene, phase_b, tokenize
from backend.python.compute.evidence_rag.schemas import (
    AGAINST,
    TRIAL_OPTION,
    CheckedClaim,
    GroundedAnswer,
    Passage,
    VerificationResult,
)

MIN_QUOTE_CHARS = 20
NEAR_QUOTE_RATIO = 0.9
MIN_STATEMENT_OVERLAP = 0.5
# Set on the tune split and developer cases before the test splits were replayed. A claim the source contradicts
# fails. Weak support passes but needs an oncologist's sign-off, because the model also scores some sound claims low.
CONTRADICTION_FAILS = 0.9
WEAK_SUPPORT = 0.5
MIN_VERBATIM_CHARS = 20
NUMBER = re.compile(r"\d+(?:\.\d+)?\s*%|(?<![\w.])\d+\.\d+(?![\w.])")
TRIAL_WORDS = re.compile(r"\b(?:trial|nct\d{8}|study enrol)", re.IGNORECASE)
GENERIC_REGIMEN_WORDS = re.compile(r"\b(?:observation|surveillance|best supportive care|hospice)\b", re.IGNORECASE)


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9.%]+", text.lower()))


def quote_match(quote: str, text: str) -> str:
    """exact, near (one long run covers at least 90% of the quote) or none."""
    wanted = _plain(quote)
    if len(wanted) < MIN_QUOTE_CHARS:
        return "none"
    body = _plain(text)
    if wanted in body:
        return "exact"
    longest = SequenceMatcher(None, wanted, body, autojunk=False).find_longest_match(0, len(wanted), 0, len(body))
    return "near" if longest.size >= NEAR_QUOTE_RATIO * len(wanted) else "none"


def _numbers(text: str) -> Set[str]:
    return {re.sub(r"\s+", "", n) for n in NUMBER.findall(text)}


def _names_for_drug(mention) -> List[str]:
    return [name for name in (mention.ingredient, mention.matched) if name]


def _contains(name: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(name.lower())}(?![a-z0-9])", text.lower()) is not None


def resolve_evidence_id(written: str, passages: Dict[str, Passage]) -> Optional[str]:
    """
    The retrieved ID a model meant, allowing only for how it wrote it: 38723373, [PMID: 38723373] or eid12.
    An identifier that does not name a retrieved source stays unresolved.
    """
    plain = re.sub(r"[\s\[\]()]", "", written).upper()
    if phase_b():
        plain = plain.removeprefix("EVIDENCE")
    plain = plain.replace("PMID:", "").replace("PMID", "").replace("CIVIC:", "")
    for evidence_id in passages:
        if plain == evidence_id.upper().replace("PMID:", "").replace("CIVIC:", ""):
            return evidence_id
    return None


def check_claim(claim, passages: Dict[str, Passage], plan: SearchPlan) -> CheckedClaim:
    problems: List[str] = []
    cited = []
    resolved_ids: List[str] = []
    written_ids = [part for written in claim.evidence_ids for part in re.split(r"[,;]", written) if part.strip()]
    for written in written_ids:
        evidence_id = resolve_evidence_id(written, passages)
        if evidence_id is None:
            problems.append(f"{written.strip()} was not in the retrieved evidence")
        else:
            resolved_ids.append(evidence_id)
            cited.append(passages[evidence_id])
    if not written_ids:
        problems.append("No evidence cited")

    match = "none"
    if cited:
        combined = " ".join(f"{p.title} {p.text}" for p in cited)
        for passage in cited:
            found = quote_match(claim.quote, passage.text)
            if found == "exact" or (found == "near" and match == "none"):
                match = found
        if match == "none":
            problems.append("The quote is not in the cited evidence")

        missing_numbers = {n for n in _numbers(claim.statement) if n not in {re.sub(r"\s+", "", x) for x in NUMBER.findall(combined)}}
        if missing_numbers:
            problems.append(f"Numbers not in the cited evidence: {', '.join(sorted(missing_numbers))}")

        for mention in find_drugs(claim.statement):
            if not any(_contains(name, combined) for name in _names_for_drug(mention)):
                problems.append(f"{mention.matched} is not in the cited evidence")

        statement_terms = {t for t in tokenize(claim.statement) if len(t) > 3}
        if statement_terms:
            evidence_terms = set(tokenize(combined))
            overlap = len(statement_terms & evidence_terms) / len(statement_terms)
            if overlap < MIN_STATEMENT_OVERLAP:
                problems.append("Most of the statement's wording is not in the cited evidence")

        if not any(matches_disease(p, plan) or (plan.genes and matches_gene(p, plan)) for p in cited):
            problems.append("The cited evidence is about neither this patient's disease nor their genes")

    support, entail, contradict = "not_checked", None, None
    if cited and not problems:
        support, entail, contradict = check_support(claim.statement, cited)
        if support == "contradicted":
            problems.append(f"The cited evidence appears to say the opposite (contradiction {contradict:.2f})")

    return CheckedClaim(
        statement=claim.statement,
        evidence_ids=list(dict.fromkeys(resolved_ids)) or [e.strip() for e in written_ids],
        quote=claim.quote,
        verified=not problems,
        quote_match=match,
        support=support,
        entailment=entail,
        contradiction=contradict,
        problems=problems,
    )


def check_support(statement: str, cited: Sequence[Passage]):
    """Whether the cited sources say what the claim says: verbatim, supported, weak, contradicted or not_checked."""
    wanted = _plain(statement)
    if len(wanted) >= MIN_VERBATIM_CHARS and any(wanted in _plain(f"{p.title} {p.text}") for p in cited):
        return "verbatim", None, None
    if not entailment.enabled():
        return "not_checked", None, None
    try:
        results = entailment.scores([(f"{p.title}. {p.text}", statement) for p in cited])
    except entailment.EntailmentUnavailable:
        return "not_checked", None, None
    entail, contradict = max(results, key=lambda r: r[0])
    if contradict >= CONTRADICTION_FAILS:
        return "contradicted", round(entail, 3), round(contradict, 3)
    return ("weak" if entail < WEAK_SUPPORT else "supported"), round(entail, 3), round(contradict, 3)


def _supports_drug(names: Sequence[str], claims: Sequence[CheckedClaim], passages: Dict[str, Passage], plan: SearchPlan, wants_trial: bool) -> Optional[str]:
    """Returns None when a verified claim supports the drug, otherwise why not."""
    reason = "No verified claim's evidence names it"
    for claim in claims:
        if not claim.verified:
            continue
        for evidence_id in claim.evidence_ids:
            passage = passages[evidence_id]
            if not any(_contains(name, f"{passage.title} {passage.text}") for name in names):
                continue
            # A drug's general evidence says nothing about this patient's alteration.
            if plan.target_genes and not matches_target_gene(passage, plan):
                reason = f"{evidence_id} names it but not this patient's {', '.join(plan.target_genes)}"
                continue
            if passage.stance == AGAINST and matches_disease(passage, plan):
                reason = f"{evidence_id} is evidence against it"
                continue
            if passage.stance == TRIAL_OPTION and not wants_trial:
                reason = f"{evidence_id} is a recruiting trial, which shows it is being studied, not that it works"
                continue
            return None
    return reason


def verify_answer(answer: GroundedAnswer, passages: Sequence[Passage], plan: SearchPlan) -> VerificationResult:
    table = {p.evidence_id: p for p in passages}
    claims = [check_claim(c, table, plan) for c in answer.claims]
    problems: List[str] = []
    supported: List[str] = []
    text = answer.recommendation or ""

    if not any(c.verified for c in claims):
        problems.append("No claim could be verified against the retrieved evidence")

    wants_trial = bool(TRIAL_WORDS.search(text))
    for mention in recommended(find_drugs(text)):
        why_not = _supports_drug(_names_for_drug(mention), claims, table, plan, wants_trial)
        if why_not:
            problems.append(f"{mention.ingredient or mention.matched}: {why_not}")
        elif mention.ingredient:
            supported.append(mention.ingredient)
    for name in unrecognised_drug_names(text):
        why_not = _supports_drug([name], claims, table, plan, wants_trial)
        if why_not:
            problems.append(f"{name}: {why_not}")
        else:
            supported.append(name)

    if text and not supported and not GENERIC_REGIMEN_WORDS.search(text):
        problems.append("The recommendation names no treatment the evidence supports")

    return VerificationResult(
        passed=not problems,
        claims=claims,
        problems=problems,
        supported_drugs=list(dict.fromkeys(supported)),
    )
