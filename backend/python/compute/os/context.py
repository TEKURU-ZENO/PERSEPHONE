"""
Clinical Case Context Module for PERSEPHONE OS v2.0.
Defines the single authoritative unit of execution across all 5 planes and 20 agents,
owning run-isolated blackboard, event stream, provenance ledger, observability,
explicit missingness map, and post-pipeline GovernanceDecisionRecord.
"""
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
from enum import Enum
import time
from backend.python.compute.os.contracts.case import ExecutionRunMetadata
from backend.python.compute.os.run_state import (
    RunScopedBlackboard,
    RunScopedEventBus,
    RunScopedObservability,
    RunScopedProvenanceLedger,
)


class PipelineState(str, Enum):
    INITIALIZING = "initializing"
    INGESTING = "ingesting"
    ANALYZING = "analyzing"
    SIMULATING = "simulating"
    EVALUATING = "evaluating"
    GOVERNANCE_CHECK = "governance_check"
    CLINICIAN_REVIEW = "clinician_review"
    REPORTING = "reporting"
    COMPLETED = "completed"
    ABSTAINED = "abstained"
    FAILED = "failed"


@dataclass
class ClinicalCaseContext:
    """
    Authoritative, run-isolated state container representing one clinical case execution.
    Every plane and council agent reads from and writes typed outputs to this context.
    """
    case_id: str
    run_id: str = field(default_factory=lambda: f"RUN-{int(time.time()*1000)}")
    patient_twin: Dict[str, Any] = field(default_factory=dict)
    inputs: Dict[str, Any] = field(default_factory=dict)
    blackboard: Optional[RunScopedBlackboard] = None
    event_bus: Optional[RunScopedEventBus] = None
    provenance_ledger: Optional[RunScopedProvenanceLedger] = None
    observability: Optional[RunScopedObservability] = None
    record_provenance: Dict[str, Any] = field(default_factory=dict)
    missingness_map: Dict[str, str] = field(default_factory=dict)
    dag_waves: List[List[str]] = field(default_factory=list)
    evidence_graph: Dict[str, Any] = field(default_factory=dict)
    simulation_state: Dict[str, Any] = field(default_factory=dict)
    agent_states: Dict[str, Any] = field(default_factory=dict)
    agent_executions: List[Dict[str, Any]] = field(default_factory=list)
    governance_state: Dict[str, Any] = field(default_factory=dict)
    final_report: Dict[str, Any] = field(default_factory=dict)
    provenance_trail: List[Dict[str, Any]] = field(default_factory=list)
    telemetry: Dict[str, Any] = field(default_factory=dict)
    execution_status: PipelineState = PipelineState.INITIALIZING
    idempotency_key: Optional[str] = None
    created_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    def __post_init__(self):
        if self.blackboard is None:
            self.blackboard = RunScopedBlackboard(self.run_id)
        if self.event_bus is None:
            self.event_bus = RunScopedEventBus(self.run_id)
        if self.provenance_ledger is None:
            self.provenance_ledger = RunScopedProvenanceLedger(self.run_id)
        if self.observability is None:
            self.observability = RunScopedObservability(self.run_id)

    @property
    def pipeline_state(self) -> PipelineState:
        return self.execution_status

    @pipeline_state.setter
    def pipeline_state(self, val: PipelineState):
        self.execution_status = val

    @classmethod
    def create(cls, raw_payload: Dict[str, Any], run_meta: Optional[ExecutionRunMetadata] = None) -> "ClinicalCaseContext":
        patient = raw_payload.get("patient") or raw_payload.get("case") or raw_payload
        meta = run_meta or ExecutionRunMetadata(case_id=str(patient.get("id")))
        bb = RunScopedBlackboard(meta.run_id)
        bb.write("patient_twin", patient, writer="kernel")

        return cls(
            case_id=meta.case_id,
            run_id=meta.run_id,
            patient_twin=patient,
            inputs=raw_payload,
            blackboard=bb,
            idempotency_key=meta.idempotency_key,
            execution_status=PipelineState.INITIALIZING,
        )

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "run_id": self.run_id,
            "execution_status": self.execution_status.value,
            "patient_id": self.patient_twin.get("id"),
            "patient_name": self.patient_twin.get("name"),
            "cancer_type": self.patient_twin.get("cancer_type"),
            "governance_status": self.governance_state.get("decision_status", "PENDING"),
            "dag_waves_count": len(self.dag_waves),
            "events_recorded": len(self.provenance_trail),
            "created_at": self.created_at,
        }
