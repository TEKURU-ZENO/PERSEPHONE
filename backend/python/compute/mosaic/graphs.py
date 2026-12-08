"""
Three Strictly Separated Graphs for PERSEPHONE MOSAIC:
1. `PatientStateGraph`: What is observed in THIS patient, when, how, and with what missingness/uncertainty.
   Retrieved papers, external trials, and inferred mutation consequences are strictly rejected if submitted
   as observed patient evidence (`EpistemicClass.OBSERVED_CLINICAL_MEASUREMENT`).
2. `BiologicalEvidenceGraph`: External biomedical & clinical knowledge (`variant -> gene -> pathway -> drug -> evidence -> trial`)
   carrying strength grades, citations, and contradiction edges.
3. `MosaicExecutionDAG`: What is computed, in dependency order, emitting typed `StageResult` records with
   model versions, input provenance, uncertainty, limitations, and explicit abstention flags.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from backend.python.compute.common.provenance_contract import (
    EpistemicClass,
    MissingnessStatus,
    ProvenanceViolationError,
    inspect_for_synthetic_contamination,
    summarize_explicit_missingness,
)


VALID_OBSERVED_DOMAINS = frozenset({
    "diagnosis",
    "demographics",
    "genomic_somatic",
    "genomic_germline",
    "longitudinal_biomarker",
    "radiology_recist",
    "pathology_wsi",
    "organ_lab",
    "treatment_exposure",
    "clinical_outcome",
})

EXTERNAL_EVIDENCE_PREFIXES = ("pmid:", "nct", "civic:", "moalmanac:", "fda:", "guideline:")


@dataclass(frozen=True)
class ObservedPatientNode:
    node_id: str
    domain: str
    feature_name: str
    value: Any
    unit: Optional[str]
    timestamp: str
    measurement_method: str
    uncertainty: Optional[Dict[str, Any]]
    source_record_id: str
    epistemic_class: str = EpistemicClass.OBSERVED_CLINICAL_MEASUREMENT.value
    missingness_status: str = MissingnessStatus.COMPLETE.value


@dataclass(frozen=True)
class EvidenceEdge:
    source_id: str
    relation: str
    target_id: str
    evidence_level: str
    source_citation: str
    contradicted: bool = False


@dataclass(frozen=True)
class StageResult:
    stage_name: str
    model_id: str
    model_revision: str
    inputs_used: List[str]
    source_references: List[str]
    output: Dict[str, Any]
    uncertainty: Optional[Dict[str, Any]]
    limitations: List[str]
    supporting_evidence: List[str]
    dependencies: List[str]
    abstained: bool
    abstention_reason: Optional[str] = None
    fallback_used: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class PatientStateGraph:
    """
    Canonical observed-state graph for one patient.
    Rejects external literature/hypotheses from masquerading as observed patient nodes.
    """

    def __init__(self, patient_id: str, provenance_contract: Dict[str, Any]):
        self.patient_id = str(patient_id)
        self.provenance_contract = dict(provenance_contract)
        self.nodes: Dict[str, ObservedPatientNode] = {}
        self.temporal_edges: List[Tuple[str, str, str]] = []
        self.missingness_map: Dict[str, str] = {}

    def add_observation(self, node: ObservedPatientNode) -> None:
        if node.domain not in VALID_OBSERVED_DOMAINS:
            raise ProvenanceViolationError(f"Unsupported PatientStateGraph domain '{node.domain}'.")
        if node.epistemic_class not in (
            EpistemicClass.OBSERVED_CLINICAL_MEASUREMENT.value,
            EpistemicClass.EXPERIMENTAL_MEASUREMENT.value,
        ):
            raise ProvenanceViolationError(
                f"Cannot insert '{node.epistemic_class}' into PatientStateGraph as patient observation; "
                "model estimates and literature claims belong in BiologicalEvidenceGraph or StageResult."
            )
        low_val = str(node.value or "").strip().lower()
        if any(low_val.startswith(p) for p in EXTERNAL_EVIDENCE_PREFIXES) and node.domain != "clinical_outcome":
            raise ProvenanceViolationError(
                f"External citation '{node.value}' cannot be added as an observed patient measurement."
            )
        self.nodes[node.node_id] = node

    def link_temporal(self, earlier_node_id: str, later_node_id: str, relation: str = "FOLLOWS") -> None:
        if earlier_node_id not in self.nodes or later_node_id not in self.nodes:
            raise KeyError("Both temporal nodes must exist in PatientStateGraph.")
        self.temporal_edges.append((earlier_node_id, relation, later_node_id))

    @classmethod
    def from_patient_record(
        cls,
        patient: Dict[str, Any],
        *,
        strict_scientific_mode: bool = True,
    ) -> "PatientStateGraph":
        audit = inspect_for_synthetic_contamination(patient, strict_scientific_mode=strict_scientific_mode)
        if audit.get("is_legacy_or_synthetic_fixture") or (
            strict_scientific_mode and not audit.get("valid_for_scientific_pipeline", False)
        ):
            raise ProvenanceViolationError(
                f"Synthetic/demo/unverified record rejected from PatientStateGraph: {audit.get('synthetic_markers')}"
            )
        pid = str(patient.get("id") or patient.get("patient_id") or audit["contract"]["source_record_id"])
        graph = cls(pid, audit["contract"])
        graph.missingness_map = summarize_explicit_missingness(patient)

        diag = patient.get("cancer_type") or patient.get("diagnosis") or patient.get("cancerType")
        if diag:
            graph.add_observation(ObservedPatientNode(
                node_id="obs:diagnosis",
                domain="diagnosis",
                feature_name="primary_diagnosis",
                value=str(diag),
                unit=None,
                timestamp=str(patient.get("diagnosis_date") or audit["contract"]["collection_time"]),
                measurement_method="Clinical histology / pathology record",
                uncertainty={"stage": patient.get("stage") or "UNSPECIFIED"},
                source_record_id=pid,
            ))

        labs = patient.get("labs") or patient.get("organ_function") or patient.get("organFunction") or {}
        for k, v in labs.items():
            if v is not None:
                graph.add_observation(ObservedPatientNode(
                    node_id=f"obs:lab:{k}",
                    domain="organ_lab",
                    feature_name=str(k),
                    value=float(v) if isinstance(v, (int, float)) else v,
                    unit=None,
                    timestamp=str(labs.get("timestamp") or audit["contract"]["collection_time"]),
                    measurement_method="Clinical laboratory panel",
                    uncertainty=None,
                    source_record_id=pid,
                ))

        variants = patient.get("variants") or patient.get("somatic_mutations") or (patient.get("genomics") or {}).get("variants") or []
        for idx, var in enumerate(variants):
            graph.add_observation(ObservedPatientNode(
                node_id=f"obs:var:{idx}",
                domain="genomic_somatic",
                feature_name="somatic_alteration",
                value=var,
                unit=None,
                timestamp=str(audit["contract"]["collection_time"]),
                measurement_method="Targeted panel / WES / VCF",
                uncertainty=None,
                source_record_id=pid,
            ))

        timeline = patient.get("timeline") or patient.get("visits") or []
        prev_id: Optional[str] = None
        for idx, pt in enumerate(timeline):
            if not isinstance(pt, dict):
                continue
            nid = f"obs:visit:{idx}"
            val = pt.get("psa") if pt.get("psa") is not None else (
                pt.get("tumor_diameter_mm") if pt.get("tumor_diameter_mm") is not None else pt.get("value")
            )
            dom = "radiology_recist" if pt.get("tumor_diameter_mm") is not None else "longitudinal_biomarker"
            ts_raw = pt.get("day") if pt.get("day") is not None else (pt.get("elapsed_days") if pt.get("elapsed_days") is not None else pt.get("timestamp"))
            if ts_raw is None:
                continue
            graph.add_observation(ObservedPatientNode(
                node_id=nid,
                domain=dom,
                feature_name="serial_measurement",
                value=val,
                unit="mm" if dom == "radiology_recist" else "ng/mL",
                timestamp=str(ts_raw),
                measurement_method="Serial longitudinal follow-up",
                uncertainty={"treatment": pt.get("treatment") if pt.get("treatment") is not None else pt.get("on_treatment")},
                source_record_id=pid,
            ))
            if prev_id is not None:
                graph.link_temporal(prev_id, nid, "SERIAL_VISIT")
            prev_id = nid

        return graph

    def summary(self) -> Dict[str, Any]:
        return {
            "patient_id": self.patient_id,
            "observed_node_count": len(self.nodes),
            "domains_present": sorted({n.domain for n in self.nodes.values()}),
            "temporal_edges": len(self.temporal_edges),
            "missingness_map": self.missingness_map,
            "provenance_contract": self.provenance_contract,
        }


class BiologicalEvidenceGraph:
    """
    External biomedical & clinical knowledge graph (`variant -> gene -> pathway -> drug -> evidence -> trial`).
    Maintained strictly separate from observed patient state.
    """

    def __init__(self):
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.edges: List[EvidenceEdge] = []

    def add_node(self, node_id: str, node_type: str, label: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        self.nodes[node_id] = {
            "node_id": node_id,
            "node_type": node_type,
            "label": label,
            "metadata": dict(metadata or {}),
        }

    def add_edge(self, edge: EvidenceEdge) -> None:
        self.edges.append(edge)

    def query_relations_for_gene(self, gene: str) -> List[Dict[str, Any]]:
        g_up = str(gene or "").strip().upper()
        matched = []
        for e in self.edges:
            if g_up and (g_up in e.source_id.upper() or g_up in e.target_id.upper()):
                matched.append(asdict(e))
        return matched

    def summary(self) -> Dict[str, Any]:
        return {
            "node_count": len(self.nodes),
            "edge_count": len(self.edges),
            "contradicted_edges": sum(1 for e in self.edges if e.contradicted),
        }


class MosaicExecutionDAG:
    """
    Dependency-ordered computation DAG ensuring typed stage outputs without cross-stage voting.
    Stages declare explicit dependencies and run in topological order.
    """

    def __init__(self):
        self._stages: List[Tuple[str, Sequence[str], Callable[[Dict[str, StageResult]], StageResult]]] = []

    def register_stage(
        self,
        name: str,
        dependencies: Sequence[str],
        fn: Callable[[Dict[str, StageResult]], StageResult],
    ) -> None:
        self._stages.append((name, list(dependencies), fn))

    def execute(self) -> Dict[str, StageResult]:
        completed: Dict[str, StageResult] = {}
        pending = list(self._stages)
        while pending:
            progressed = False
            next_pending = []
            for name, deps, fn in pending:
                if all(d in completed for d in deps):
                    res = fn(completed)
                    completed[name] = res
                    progressed = True
                else:
                    next_pending.append((name, deps, fn))
            if not progressed:
                unresolved = [n for n, _, _ in pending]
                raise ValueError(f"Cycle or missing dependency in MosaicExecutionDAG: {unresolved}")
            pending = next_pending
        return completed
