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
