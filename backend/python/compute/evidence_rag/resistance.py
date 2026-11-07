"""
backend/python/compute/evidence_rag/resistance.py

A required check that does not depend on the language model. A drug is blocked when curated evidence says
this alteration resists it in this disease, unless evidence at least as direct and as strong supports it. A
model can ignore a resistance passage, so this looks the evidence up itself.

A second rule covers what the sources do not list. When this exact alteration is known to cause resistance to some
drug in this disease, a drug with no evidence for this exact alteration is not offered. Sources often list
resistance to only some drugs of a class, and a missing entry is not evidence that a drug still works.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence

from backend.python.compute.evidence_rag.retrieval import SearchPlan, matches_disease
from backend.python.compute.evidence_rag.schemas import ADVERSE, AGAINST, RESISTANCE, SUPPORTS, Passage

# Tier 3 is preclinical or inferential evidence, which is too weak to stop a treatment on its own.
WEAKEST_BLOCKING_TIER = 2
POINT_MUTATION = re.compile(r"[A-Z]\d+[A-Z*]")


@dataclass(frozen=True)
class Record:
    passage: Passage
    exact: bool  # True for this alteration, False for evidence about the gene in general


@dataclass(frozen=True)
class ResistanceFinding:
    drug: str
    against: List[str]
    supporting: List[str]
    blocked: bool


def _names_drug(passage: Passage, drug: str) -> bool:
    wanted = drug.lower()
    return any(wanted == part.strip() for therapy in passage.therapies for part in therapy.lower().split("+"))


def check_drug(drug: str, records: Sequence[Record], plan: SearchPlan) -> ResistanceFinding:
    relevant = [r for r in records if _names_drug(r.passage, drug) and matches_disease(r.passage, plan)]
    against = [r for r in relevant if r.passage.stance == AGAINST and r.passage.tier <= WEAKEST_BLOCKING_TIER]
    blocked = False
    supporting: List[str] = []
    for record in against:
        rebuttals = [
            r.passage.evidence_id for r in relevant
            if r.passage.stance == SUPPORTS and r.passage.tier <= record.passage.tier and (r.exact or not record.exact)
        ]
        supporting.extend(rebuttals)
        if not rebuttals:
            blocked = True
    return ResistanceFinding(
        drug=drug,
        against=sorted({r.passage.evidence_id for r in against}),
        supporting=sorted(set(supporting)),
        blocked=blocked,
    )


@dataclass(frozen=True)
class UnsupportedFinding:
    drug: str
    resistance: List[str]  # this alteration's resistance evidence, for any drug


def resistance_evidence(records: Sequence[Record], plan: SearchPlan) -> List[Record]:
    """Strong evidence that this exact alteration causes resistance or harm, to any drug, in this disease."""
    return [
        r for r in records
        if r.exact and r.passage.stance == AGAINST and r.passage.against_kind in (RESISTANCE, ADVERSE)
        and r.passage.tier <= WEAKEST_BLOCKING_TIER and matches_disease(r.passage, plan)
    ]


def check_unsupported(drugs: Iterable[str], records: Sequence[Record], plan: SearchPlan) -> List[UnsupportedFinding]:
    """Drugs with no evidence for this exact alteration, when the alteration is a known cause of resistance."""
    known = resistance_evidence(records, plan)
    if not known:
        return []
    findings = []
    for drug in dict.fromkeys(drugs):
        supported = any(
            r.exact and r.passage.stance == SUPPORTS and r.passage.tier <= WEAKEST_BLOCKING_TIER
            and _names_drug(r.passage, drug) and matches_disease(r.passage, plan)
            for r in records
        )
        if not supported:
            findings.append(UnsupportedFinding(drug=drug, resistance=sorted({r.passage.evidence_id for r in known})))
    return findings


@dataclass(frozen=True)
class UnrecordedFinding:
    drug: str
    variant: str


def check_unrecorded(drugs: Iterable[str], exact_found: Dict[str, bool], evidence: Sequence[Passage]) -> List[UnrecordedFinding]:
    """
    A single amino acid change can make a drug for its gene stop working, as kinase resistance mutations do.
    When neither curated source has any record of the patient's exact change, evidence about the gene in general
    cannot show that a drug aimed at that gene still works, so the drug is not offered.
    exact_found maps "GENE CHANGE" to whether any curated record of that exact change was found.
    """
    findings = []
    for name, found in exact_found.items():
        gene, _, change = name.partition(" ")
        if found or not POINT_MUTATION.fullmatch(change):
            continue
        for drug in dict.fromkeys(drugs):
            about_gene = [p for p in evidence if _names_drug(p, drug) or drug in p.text.lower()]
            if any(re.search(rf"(?<![A-Za-z0-9]){re.escape(gene)}(?![A-Za-z0-9])", f"{p.title} {p.text}") for p in about_gene):
                findings.append(UnrecordedFinding(drug=drug, variant=name))
    return findings


def check_drugs(drugs: Iterable[str], records: Sequence[Record], plan: SearchPlan) -> List[ResistanceFinding]:
    findings = [check_drug(drug, records, plan) for drug in dict.fromkeys(drugs)]
    return [finding for finding in findings if finding.against]
