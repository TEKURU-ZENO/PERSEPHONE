"""
backend/python/compute/evidence_rag/schemas.py

Data passed between the evidence pipeline's steps.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from backend.python.compute.clinical_evidence.schemas import EvidenceRecommendation

SUPPORTS = "supports"
AGAINST = "against"
NEUTRAL = "neutral"
TRIAL_OPTION = "trial_option"
# Why evidence is against a drug. Resistance and harm are reasons not to give it. No benefit means a study found
# the drug did not work better with this alteration, which makes it a poor choice but not a contraindication.
RESISTANCE = "resistance"
ADVERSE = "adverse"
NO_BENEFIT = "no_benefit"


class Passage(BaseModel):
    evidence_id: str = Field(description="CIVIC:EID1, MOA:1, FDA:<set id>, PMID:123 or NCT012")
    source: str = Field(description="civic, moalmanac, fda_label, pubmed or clinicaltrials")
    title: str
    text: str
    url: str
    pmid: Optional[str] = None
    nct_id: Optional[str] = None
    year: Optional[str] = None
    tier: int = Field(default=3, description="1 is the strongest kind of source, 4 the weakest")
    stance: str = NEUTRAL
    against_kind: Optional[str] = Field(default=None, description="For evidence against a drug: resistance, adverse or no_benefit")
    disease: Optional[str] = None
    therapies: List[str] = Field(default_factory=list)
    retrieved_at: str = ""


class GroundedClaim(BaseModel):
    statement: str = Field(description="One clinical statement")
    evidence_ids: List[str] = Field(default_factory=list, description="IDs of the evidence blocks it rests on")
    quote: str = Field(default="", description="Exact words copied from one cited evidence block")


class GroundedAnswer(BaseModel):
    """What the language model may return. It has no field for gate results or evidence levels."""

    recommendation: Optional[str] = Field(default=None, description="The drug or regimen, or null when abstaining")
    claims: List[GroundedClaim] = Field(default_factory=list)
    abstain: bool = False
    abstain_reason: Optional[str] = None


class CheckedClaim(BaseModel):
    statement: str
    evidence_ids: List[str] = Field(default_factory=list)
    quote: str = ""
    verified: bool = False
    quote_match: str = Field(default="none", description="exact, near or none")
    support: str = Field(default="not_checked", description="verbatim, supported, weak, contradicted or not_checked")
    entailment: Optional[float] = Field(default=None, description="Entailment model probability that the cited source supports the claim")
    contradiction: Optional[float] = None
    problems: List[str] = Field(default_factory=list)


class VerificationResult(BaseModel):
    passed: bool = False
    claims: List[CheckedClaim] = Field(default_factory=list)
    problems: List[str] = Field(default_factory=list, description="Problems with the recommendation as a whole")
    supported_drugs: List[str] = Field(default_factory=list)


class NodeTrace(BaseModel):
    node: str
    status: str
    elapsed_ms: float = 0.0
    detail: str = ""


class EvidenceDagResult(BaseModel):
    status: str = Field(description="RECOMMENDED, ABSTAINED, EVIDENCE_ONLY, INSUFFICIENT_EVIDENCE or SOURCES_UNAVAILABLE")
    recommendation: EvidenceRecommendation
    raw_recommendation: Optional[str] = Field(default=None, description="What the model proposed before any checks")
    provider: Optional[str] = None
    model: Optional[str] = None
    verification: Optional[VerificationResult] = None
    repair_attempted: bool = False
    evidence: List[Passage] = Field(default_factory=list, description="Passages shown to the model")
    evidence_retrieved_count: int = 0
    evidence_hash: Optional[str] = None
    queries: List[str] = Field(default_factory=list)
    follow_up_searches: int = 0
    conflicts: List[str] = Field(default_factory=list)
    source_errors: Dict[str, str] = Field(default_factory=dict)
    notes: List[str] = Field(default_factory=list)
    trace: List[NodeTrace] = Field(default_factory=list)
    model_hypotheses: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Cached CellGemma predictions for the proposed drugs, added after the gate. Labelled model hypotheses: "
                    "they are not evidence and take no part in any check.")
