"""
Run-Isolated Execution Resources for PERSEPHONE OS v2.0.

Replaces shared mutable global state during case execution with strictly run-scoped
instances (`RunScopedBlackboard`, `RunScopedEventBus`, `RunScopedProvenanceLedger`,
`RunScopedObservability`), eliminating cross-case provenance and blackboard contamination
under concurrent multi-threaded execution.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set

from backend.python.compute.ai_runtime.agents.blackboard import BlackboardMemory
from backend.python.compute.os.contracts.events import EventContract
from backend.python.compute.os.event_bus import OSEventBus
from backend.python.compute.os.observability import OSObservabilityMonitor
from backend.python.compute.os.provenance import ProvenanceLedger


class RunScopedBlackboard(BlackboardMemory):
    """
    Isolated BlackboardMemory bound to a single `run_id`.
    Tracks exact key writers, published DAG artifacts, and invalid/stale data propagation.
    """

    def __init__(self, run_id: str):
        super().__init__()
        self.run_id = run_id
        self._published_artifacts: Set[str] = set()
        self._invalid_artifacts: Dict[str, str] = {}
        self._writer_by_key: Dict[str, str] = {}
        self._write_log: List[Dict[str, Any]] = []

    def write(self, key: str, value: Any, writer: str = "kernel") -> None:
        with self._lock:
            self._data[key] = value
            self._writer_by_key[key] = writer
            if value is not None:
                self._published_artifacts.add(key)
            self._write_log.append({
                "key": key,
                "writer": writer,
                "non_null": value is not None,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            })

    def mark_published(self, artifacts: List[str], writer: str) -> None:
        with self._lock:
            for art in artifacts:
                self._published_artifacts.add(art)
                self._writer_by_key.setdefault(art, writer)

    def mark_invalid(self, artifacts: List[str], reason: str) -> None:
        with self._lock:
            for art in artifacts:
                self._invalid_artifacts[art] = reason
                self._published_artifacts.discard(art)

    def has_valid_artifact(self, artifact: str) -> bool:
        with self._lock:
            if artifact in self._invalid_artifacts:
                return False
            if artifact in self._published_artifacts:
                return True
            return self._data.get(artifact) is not None

    def get_invalid_reason(self, artifact: str) -> Optional[str]:
        with self._lock:
            return self._invalid_artifacts.get(artifact)

    def snapshot_metadata(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "run_id": self.run_id,
                "published_artifacts": sorted(self._published_artifacts),
                "invalid_artifacts": dict(self._invalid_artifacts),
                "writers": dict(self._writer_by_key),
                "writes_count": len(self._write_log),
            }


class RunScopedEventBus:
    """
    Per-run isolated event stream that records local subscriber failures explicitly
    and mirrors events to the global `OSEventBus` indexed by `run_id`.
    """

    def __init__(self, run_id: str, global_bus: Optional[OSEventBus] = None):
        self.run_id = run_id
        self._global_bus = global_bus or OSEventBus()
        self._lock = threading.Lock()
        self._events: List[EventContract] = []
        self._subscribers: List[Callable[[EventContract], None]] = []
        self._subscriber_errors: List[Dict[str, Any]] = []

    def subscribe(self, callback: Callable[[EventContract], None]) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def publish_event(
        self,
        event_type: str,
        plane: Any,
        agent_name: str,
        payload: Dict[str, Any],
        parent_event_id: Optional[str] = None,
    ) -> EventContract:
        plane_val = plane.value if hasattr(plane, "value") else str(plane)
        with self._lock:
            effective_parent = parent_event_id or (self._events[-1].event_id if self._events else None)

        event = self._global_bus.publish_event(
            event_type=event_type,
            plane=plane_val,
            agent_name=agent_name,
            payload=payload,
            run_id=self.run_id,
            parent_event_id=effective_parent,
        )
        with self._lock:
            self._events.append(event)
            subs = list(self._subscribers)

        for sub in subs:
            try:
                sub(event)
            except Exception as err:
                with self._lock:
                    self._subscriber_errors.append({
                        "run_id": self.run_id,
                        "event_id": event.event_id,
                        "subscriber": getattr(sub, "__name__", repr(sub)),
                        "error": f"{type(err).__name__}: {err}",
                    })
        return event

    def get_events(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [e.to_dict() for e in self._events]

    def get_subscriber_errors(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._subscriber_errors) + self._global_bus.get_subscriber_errors(run_id=self.run_id)


class RunScopedProvenanceLedger:
    """
    Strictly run-isolated Merkle provenance chain.
    Every entry's `parent_hash` links ONLY to the previous entry within `self.run_id`,
    making cross-case provenance contamination structurally impossible.
    """

    def __init__(self, run_id: str, global_ledger: Optional[ProvenanceLedger] = None):
        self.run_id = run_id
        self._global_ledger = global_ledger or ProvenanceLedger()
        self._lock = threading.Lock()
        self._last_hash: Optional[str] = None

    def record_step(
        self,
        agent_id: str,
        plane: str,
        action: str,
        input_data: Any,
        output_data: Any,
        evidence_sources: Optional[List[str]] = None,
        warnings: Optional[List[str]] = None,
        errors: Optional[List[str]] = None,
    ) -> str:
        with self._lock:
            prov_hash = self._global_ledger.record_entry(
                agent_name=agent_id,
                action=action,
                input_data=input_data,
                output_data=output_data,
                parent_hash=self._last_hash,
                run_id=self.run_id,
                plane=plane,
                evidence_sources=evidence_sources,
                warnings=warnings,
                errors=errors,
            )
            self._last_hash = prov_hash
            return prov_hash

    @property
    def merkle_leaf_hash(self) -> Optional[str]:
        with self._lock:
            return self._last_hash

    def get_chain(self) -> List[Dict[str, Any]]:
        return self._global_ledger.get_chain(run_id=self.run_id)

    def verify_integrity(self) -> Dict[str, Any]:
        return self._global_ledger.verify_chain_integrity(run_id=self.run_id)


class RunScopedObservability:
    """Per-run execution telemetry isolated from concurrent cases."""

    def __init__(self, run_id: str, global_monitor: Optional[OSObservabilityMonitor] = None):
        self.run_id = run_id
        self._global_monitor = global_monitor or OSObservabilityMonitor()
        self._lock = threading.Lock()
        self.plane_latencies_ms: Dict[str, float] = {}
        self.agent_retries: Dict[str, int] = {}
        self.errors: List[Dict[str, str]] = []

    def record_agent_latency(self, plane: str, latency_ms: float) -> None:
        with self._lock:
            self.plane_latencies_ms[plane] = round(self.plane_latencies_ms.get(plane, 0.0) + latency_ms, 2)

    def record_retry(self, agent_id: str) -> None:
        with self._lock:
            self.agent_retries[agent_id] = self.agent_retries.get(agent_id, 0) + 1

    def record_error(self, plane: str, agent_id: str, error_msg: str) -> None:
        with self._lock:
            self.errors.append({"plane": plane, "agent_id": agent_id, "error": error_msg})
        self._global_monitor.record_error(plane, error_msg)

    def finalize_run(self, total_elapsed_ms: float, governance_status: str) -> Dict[str, Any]:
        with self._lock:
            latencies = dict(self.plane_latencies_ms)
            retries = dict(self.agent_retries)
            errs = list(self.errors)
        self._global_monitor.record_run(total_elapsed_ms, governance_status, latencies)
        return {
            "run_id": self.run_id,
            "total_elapsed_ms": total_elapsed_ms,
            "plane_latencies_ms": latencies,
            "agent_retries": retries,
            "errors": errs,
        }
