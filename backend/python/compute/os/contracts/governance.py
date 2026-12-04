"""
Governance Decision Contract Schema v2.0 for PERSEPHONE OS.
Standardizes authoritative post-pipeline clinical governance assessments,
abstention reason codes, and immutable cryptographic decision hashes.
"""
from typing import Dict, List, Any, Optional
from enum import Enum
from dataclasses import dataclass, field
import hashlib
import json
import time


class GovernanceStatus(str, Enum):
    SUPPORTED = "SUPPORTED"
    CAUTION = "CAUTION"
    ABSTAIN = "ABSTAIN"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    SYSTEM_ERROR = "SYSTEM_ERROR"


class AbstentionReasonCode(str, Enum):
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    SAFETY_CONTRAINDICATION = "SAFETY_CONTRAINDICATION"
    MULTIMODAL_DISCORDANCE = "MULTIMODAL_DISCORDANCE"
    GOVERNANCE_POLICY = "GOVERNANCE_POLICY"


@dataclass
class GovernanceDecisionRecord:
    status: GovernanceStatus
    abstention_code: Optional[AbstentionReasonCode] = None
    calibrated_confidence: Optional[float] = None
    reasons: List[str] = field(default_factory=list)
    blocking_findings: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)
    evidence_sufficiency: str = "SUFFICIENT"
    safety_assessment: Dict[str, Any] = field(default_factory=dict)
    discordance_score: float = 0.0
    provenance_refs: List[str] = field(default_factory=list)
    evaluated_agents: List[str] = field(default_factory=list)
    required_actions: List[str] = field(default_factory=list)
    clinician_review_required: bool = True
    version: str = "2.0"
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    decision_hash: str = ""

    def __post_init__(self):
        if not self.decision_hash:
            canonical = json.dumps({
                "version": self.version,
                "status": self.status.value,
                "abstention_code": self.abstention_code.value if self.abstention_code else None,
                "calibrated_confidence": self.calibrated_confidence,
                "reasons": list(self.reasons),
                "blocking_findings": self.blocking_findings,
                "warnings": self.warnings,
                "discordance_score": round(float(self.discordance_score), 4),
                "evaluated_agents": sorted(self.evaluated_agents),
            }, sort_keys=True, default=str)
            self.decision_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> Dict[str, Any]:
        is_abstain = self.status in (
            GovernanceStatus.ABSTAIN,
            GovernanceStatus.INSUFFICIENT_EVIDENCE,
            GovernanceStatus.SYSTEM_ERROR,
        )
        return {
            "version": self.version,
            "status": self.status.value,
            "decision_status": self.status.value,
            "abstention_code": self.abstention_code.value if self.abstention_code else None,
            "abstention_reason": self.abstention_code.value if self.abstention_code else None,
            "confidence": self.calibrated_confidence,
            "is_abstaining": is_abstain,
            "reasons": list(self.reasons),
            "blocking_findings": list(self.blocking_findings),
            "warnings": list(self.warnings),
            "evidence_sufficiency": self.evidence_sufficiency,
            "safety_assessment": dict(self.safety_assessment),
            "discordance_score": self.discordance_score,
            "provenance_refs": list(self.provenance_refs),
            "evaluated_agents": list(self.evaluated_agents),
            "required_actions": list(self.required_actions),
            "clinician_review_required": self.clinician_review_required,
            "timestamp": self.timestamp,
            "provenance_hash": self.decision_hash,
        }
