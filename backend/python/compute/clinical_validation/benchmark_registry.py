"""
Unified Benchmark Registry & Contract Validator for PERSEPHONE (Section 5A).

Enforces the mandatory 13-field Benchmark Contract aligned with TRIPOD+AI and
PROBAST+AI reporting standards across all 14 PERSEPHONE scientific subsystems.
No model or capability may claim validation or promotion without a locked contract
record and a transparent PromotionVerdict (including negative and null findings).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.python.compute.common.provenance_contract import PopulationCategory

ROOT = Path(__file__).resolve().parents[4]
PORTFOLIO_JSON = ROOT / "research" / "results" / "master_benchmark_portfolio.json"
EVIDENCE_PORTFOLIO_JSON = ROOT / "research" / "evidence_extensions" / "master_evidence_portfolio.json"


class BenchmarkVerdict(str, Enum):
    SUPERIORITY_DEMONSTRATED = "SUPERIORITY_DEMONSTRATED"
    NON_INFERIORITY_DEMONSTRATED = "NON_INFERIORITY_DEMONSTRATED"
    NO_MEANINGFUL_DIFFERENCE = "NO_MEANINGFUL_DIFFERENCE"
    INFERIORITY_DEMONSTRATED = "INFERIORITY_DEMONSTRATED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class PromotionDecision(str, Enum):
    PROMOTED = "PROMOTED"
    RETAINED_BASELINE = "RETAINED_BASELINE"
    GATED_EXPERIMENTAL = "GATED_EXPERIMENTAL"
    RETIRED = "RETIRED"


class EvidenceClassification(str, Enum):
    """Seven-state scientific evidence classification (PERSEPHONE Final Proof Programme)."""
    SUPERIORITY_DEMONSTRATED = "SUPERIORITY_DEMONSTRATED"
    NON_INFERIORITY_DEMONSTRATED = "NON_INFERIORITY_DEMONSTRATED"
    NO_MEANINGFUL_DIFFERENCE = "NO_MEANINGFUL_DIFFERENCE"
    BASELINE_RETAINED = "BASELINE_RETAINED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    GATED_EXPERIMENTAL = "GATED_EXPERIMENTAL"
    EXTERNAL_VALIDATION_PENDING = "EXTERNAL_VALIDATION_PENDING"


class ImplementationStatus(str, Enum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    BLOCKED = "blocked"


class ScientificEvidenceStatus(str, Enum):
    DEMONSTRATED = "demonstrated"
    NON_INFERIOR = "non_inferior"
    INCONCLUSIVE = "inconclusive"
    INSUFFICIENT = "insufficient"


REQUIRED_CONTRACT_KEYS = (
    "benchmark_id",
    "subsystem",
    "research_question",
    "intended_population",
    "population_category",
    "dataset",
    "endpoint",
    "split",
    "baselines",
    "primary_metric",
    "secondary_metrics",
    "statistical_method",
    "lock",
    "result",
    "verdict",
    "promotion_decision",
)


@dataclass
class BenchmarkContract:
    benchmark_id: str
    subsystem: str
    research_question: str
    intended_population: str
    population_category: str
    dataset: Dict[str, Any]
    endpoint: str
    split: str
    baselines: List[str]
    primary_metric: str
    secondary_metrics: Dict[str, Any]
    statistical_method: str
    lock: Dict[str, Any]
    result: Dict[str, Any]
    verdict: str
    promotion_decision: str
    tripod_probast_notes: Dict[str, str] = field(default_factory=dict)

    def validate(self) -> "BenchmarkContract":
        if self.population_category not in {e.value for e in PopulationCategory}:
            raise ValueError(f"Invalid population_category '{self.population_category}' in {self.benchmark_id}")
        if self.verdict not in {e.value for e in BenchmarkVerdict}:
            raise ValueError(f"Invalid verdict '{self.verdict}' in {self.benchmark_id}")
        if self.promotion_decision not in {e.value for e in PromotionDecision}:
            raise ValueError(f"Invalid promotion_decision '{self.promotion_decision}' in {self.benchmark_id}")
        if not self.baselines or len(self.baselines) < 1:
            raise ValueError(f"Benchmark {self.benchmark_id} must specify at least one comparator baseline.")
        if not isinstance(self.dataset, dict) or not self.dataset.get("source"):
            raise ValueError(f"Benchmark {self.benchmark_id} lacks dataset source metadata.")
        if not isinstance(self.lock, dict) or not self.lock.get("preregistration_sha256"):
            raise ValueError(f"Benchmark {self.benchmark_id} lacks preregistration lock SHA-256.")
        return self

    def to_dict(self) -> Dict[str, Any]:
        self.validate()
        return asdict(self)


class BenchmarkRegistry:
    """Central registry serving and validating PERSEPHONE's locked benchmark portfolio."""

    @classmethod
    def load_portfolio(cls, path: Path = PORTFOLIO_JSON) -> Dict[str, Any]:
        if not path.is_file():
            return {"schema_version": "2.0", "benchmarks": [], "summary": {"total": 0}}
        data = json.loads(path.read_text(encoding="utf-8"))
        for entry in data.get("benchmarks", []):
            missing = [k for k in REQUIRED_CONTRACT_KEYS if k not in entry]
            if missing:
                raise ValueError(f"Benchmark {entry.get('benchmark_id')} missing contract keys: {missing}")
            BenchmarkContract(**{k: entry[k] for k in REQUIRED_CONTRACT_KEYS}, tripod_probast_notes=entry.get("tripod_probast_notes", {})).validate()
        return data

    @classmethod
    def get_benchmark(cls, benchmark_id: str, path: Path = PORTFOLIO_JSON) -> Optional[Dict[str, Any]]:
        portfolio = cls.load_portfolio(path)
        for b in portfolio.get("benchmarks", []):
            if b["benchmark_id"] == benchmark_id:
                return b
        return None

    @classmethod
    def load_evidence_portfolio(cls, path: Path = EVIDENCE_PORTFOLIO_JSON) -> Dict[str, Any]:
        """
        Loads and strictly validates the PERSEPHONE Scientific Evidence Register & Claim-to-Evidence Matrix,
        enforcing separation of ImplementationStatus from ScientificEvidenceStatus and rejecting
        `SUPERIORITY_DEMONSTRATED` whenever external validation fields are missing or `{}`.
        """
        if not path.is_file():
            raise FileNotFoundError(f"PERSEPHONE evidence portfolio not found at {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        benchmarks = data.get("benchmarks", [])
        claims = data.get("claims", [])
        if len(benchmarks) != 14:
            raise ValueError(f"Expected all 14 preserved benchmark IDs in evidence register, got {len(benchmarks)}")
        for b_raw in benchmarks:
            EvidenceBenchmarkRecord(**b_raw).validate()
        if not claims:
            raise ValueError("Evidence portfolio must contain >= 1 ClaimToEvidenceContract record")
        for c_raw in claims:
            ClaimToEvidenceContract(**c_raw).validate()
        return data


def _has_empty_summary_dict(obj: Any) -> bool:
    """Detects empty dict `{}` placeholders inside external validation fields."""
    if isinstance(obj, dict):
        if len(obj) == 0:
            return True
        for k, v in obj.items():
            if ("external" in str(k).lower() or "summary" in str(k).lower() or "validation" in str(k).lower()) and v in ({}, [], None, ""):
                return True
            if isinstance(v, dict) and len(v) == 0:
                return True
    return False


@dataclass
class EvidenceBenchmarkRecord:
    benchmark_id: str
    subsystem: str
    preserved_d4630ee_verdict: str
    implementation_status: str
    scientific_evidence_status: str
    evidence_classification: str
    population_category: str
    intended_population: str
    external_validation: Dict[str, Any]
    external_baselines: List[str]
    primary_endpoint_and_metric: str
    effect_size_and_ci: Dict[str, Any]
    known_failure_modes: List[str]
    deployment_restriction: str
    extension_artifacts: List[str] = field(default_factory=list)

    def validate(self) -> "EvidenceBenchmarkRecord":
        if self.population_category not in {e.value for e in PopulationCategory}:
            raise ValueError(f"Invalid population_category '{self.population_category}' in {self.benchmark_id}")
        if self.implementation_status not in {e.value for e in ImplementationStatus}:
            raise ValueError(f"Invalid implementation_status '{self.implementation_status}' in {self.benchmark_id}")
        if self.scientific_evidence_status not in {e.value for e in ScientificEvidenceStatus}:
            raise ValueError(f"Invalid scientific_evidence_status '{self.scientific_evidence_status}' in {self.benchmark_id}")
        if self.evidence_classification not in {e.value for e in EvidenceClassification}:
            raise ValueError(f"Invalid evidence_classification '{self.evidence_classification}' in {self.benchmark_id}")
        if not self.external_baselines:
            raise ValueError(f"{self.benchmark_id} must declare >= 1 external baseline")
        if not self.known_failure_modes:
            raise ValueError(f"{self.benchmark_id} must document known failure modes")
        if not self.deployment_restriction.strip():
            raise ValueError(f"{self.benchmark_id} must document deployment restriction")

        # Hard anti-overclaim invariant: reject SUPERIORITY_DEMONSTRATED if external validation is missing or `{}`
        if self.evidence_classification == EvidenceClassification.SUPERIORITY_DEMONSTRATED.value:
            if self.scientific_evidence_status != ScientificEvidenceStatus.DEMONSTRATED.value:
                raise ValueError(
                    f"{self.benchmark_id}: SUPERIORITY_DEMONSTRATED requires scientific_evidence_status='demonstrated', "
                    f"got '{self.scientific_evidence_status}'"
                )
            if not isinstance(self.external_validation, dict) or not self.external_validation:
                raise ValueError(f"{self.benchmark_id}: SUPERIORITY_DEMONSTRATED rejected — external_validation is missing or empty")
            if _has_empty_summary_dict(self.external_validation):
                raise ValueError(f"{self.benchmark_id}: SUPERIORITY_DEMONSTRATED rejected — external_validation contains empty '{{}}' field")
            if not self.external_validation.get("externally_validated", False):
                raise ValueError(f"{self.benchmark_id}: SUPERIORITY_DEMONSTRATED rejected — externally_validated is False")
            if not isinstance(self.effect_size_and_ci, dict) or not self.effect_size_and_ci:
                raise ValueError(f"{self.benchmark_id}: SUPERIORITY_DEMONSTRATED requires non-empty effect_size_and_ci")
        return self


@dataclass
class ClaimToEvidenceContract:
    """
    Mandatory 12+ field Claim-to-Evidence Contract (Section 5 of Final Scientific-Proof Plan).
    Every promoted or restricted capability must satisfy this schema.
    """
    claim_id: str
    module_or_agent: str
    exact_claim_text: str
    intended_population: str
    benchmark_ids: List[str]
    dataset_ids_and_hashes: Dict[str, str]
    external_baselines: List[str]
    primary_endpoint_and_metric: str
    effect_size_and_ci: str
    evidence_classification: str
    implementation_status: str
    scientific_evidence_status: str
    known_failure_modes: str
    deployment_restriction: str
    external_validation_evidence: Dict[str, Any] = field(default_factory=dict)

    def validate(self) -> "ClaimToEvidenceContract":
        for str_field_name in (
            "claim_id",
            "module_or_agent",
            "exact_claim_text",
            "intended_population",
            "primary_endpoint_and_metric",
            "effect_size_and_ci",
            "known_failure_modes",
            "deployment_restriction",
        ):
            val = getattr(self, str_field_name)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"Claim {self.claim_id}: required field '{str_field_name}' is empty")

        if not self.benchmark_ids:
            raise ValueError(f"Claim {self.claim_id}: benchmark_ids must be non-empty")
        if not self.dataset_ids_and_hashes or any(not v for v in self.dataset_ids_and_hashes.values()):
            raise ValueError(f"Claim {self.claim_id}: dataset_ids_and_hashes must contain non-empty SHA-256 hashes")
        if not self.external_baselines:
            raise ValueError(f"Claim {self.claim_id}: external_baselines must be non-empty")
        if self.evidence_classification not in {e.value for e in EvidenceClassification}:
            raise ValueError(f"Claim {self.claim_id}: invalid evidence_classification '{self.evidence_classification}'")
        if self.implementation_status not in {e.value for e in ImplementationStatus}:
            raise ValueError(f"Claim {self.claim_id}: invalid implementation_status '{self.implementation_status}'")
        if self.scientific_evidence_status not in {e.value for e in ScientificEvidenceStatus}:
            raise ValueError(f"Claim {self.claim_id}: invalid scientific_evidence_status '{self.scientific_evidence_status}'")

        if self.evidence_classification == EvidenceClassification.SUPERIORITY_DEMONSTRATED.value:
            if self.scientific_evidence_status != ScientificEvidenceStatus.DEMONSTRATED.value:
                raise ValueError(f"Claim {self.claim_id}: SUPERIORITY_DEMONSTRATED requires scientific_evidence_status='demonstrated'")
            if not self.external_validation_evidence or _has_empty_summary_dict(self.external_validation_evidence):
                raise ValueError(
                    f"Claim {self.claim_id}: SUPERIORITY_DEMONSTRATED rejected because external_validation_evidence is missing or contains empty '{{}}'"
                )
        return self
