"""
Dependency-Aware Concurrent DAG Scheduler for PERSEPHONE OS v2.0.

Executes registered `AgentSpec`s across dynamically resolved dependency waves against
a single canonical `ClinicalCaseContext` and `RunScopedBlackboard`:
- Resolves dependencies dynamically (detecting cycles and missing upstream publishers)
- Schedules independent agents within the same wave concurrently (`ThreadPoolExecutor`)
- Blocks downstream agents when mandatory inputs are missing or invalidated (`BLOCKED_MISSING_DEPENDENCY`)
- Retries only safe, `idempotent=True` agents on transient runtime failures
- Records every execution, skip, block, and failure in `RunScopedProvenanceLedger` and `RunScopedEventBus`
- Ensures optional (`critical=False`) agent failures are contained and never alter clinical governance
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import time
from typing import Any, Callable, Dict, List, Optional, Set

from backend.python.compute.ai_runtime.agents.registry import AgentRegistry
from backend.python.compute.ai_runtime.agents.runner import (
    COMPLETED,
    FAILED,
    NO_DATA,
    NO_MODEL,
    NOT_REGISTERED,
    _evidence_through_pipeline,
    _said_not_run,
)
from backend.python.compute.ai_runtime.registry.providers import NoModelConfigured
from backend.python.compute.os.planes import AgentSpec, PlaneRegistry

BLOCKED_MISSING_DEPENDENCY = "BLOCKED_MISSING_DEPENDENCY"
NOT_RUN_MISSING_DATA = "NOT_RUN_MISSING_DATA"


class DAGScheduler:
    """
    True dependency-aware DAG scheduler for PERSEPHONE OS.
    """

    def __init__(
        self,
        specs: Optional[List[AgentSpec]] = None,
        max_workers: int = 4,
        agent_factory: Optional[Callable[[str], Any]] = None,
    ):
        self.specs = list(specs) if specs is not None else PlaneRegistry.get_all_agents()
        self.spec_by_id: Dict[str, AgentSpec] = {s.agent_id: s for s in self.specs}
        self.max_workers = max(1, int(max_workers))
        self.agent_factory = agent_factory or AgentRegistry.get_agent_class

    def compute_waves(self) -> List[List[str]]:
        return PlaneRegistry.resolve_dependency_waves(self.specs)

    def _execute_single_agent(
        self,
        spec: AgentSpec,
        blackboard: Any,
        provider: Optional[str],
        patient: Dict[str, Any],
        required_fields: Optional[Dict[str, Any]],
        observability: Any = None,
    ) -> Dict[str, Any]:
        agent_cls = self.agent_factory(spec.agent_id)
        if agent_cls is None:
            blackboard.mark_invalid(spec.publishes, f"Agent '{spec.agent_id}' is not registered.")
            return {
                "id": spec.agent_id,
                "name": spec.name,
                "plane": spec.plane.value,
                "classification": "Unregistered",
                "status": NOT_REGISTERED,
                "latency_ms": 0.0,
                "output": None,
                "error": f"Agent '{spec.agent_id}' is not registered.",
                "gate_blocked": False,
                "confidence": None,
                "critical": spec.critical,
                "retries": 0,
            }

        # Check LLM requirement upfront when no provider is configured
        if "llm_required" in spec.model_dependencies and not provider:
            return {
                "id": spec.agent_id,
                "name": spec.name,
                "plane": spec.plane.value,
                "classification": spec.plane.value,
                "status": NO_MODEL,
                "latency_ms": 0.0,
                "output": None,
                "error": "No language model is configured, so this agent did not run.",
                "gate_blocked": False,
                "confidence": None,
                "critical": spec.critical,
                "retries": 0,
            }

        max_attempts = 2 if spec.idempotent else 1
        retries = 0
        last_err: Optional[Exception] = None

        for attempt in range(max_attempts):
            agent = agent_cls()
            t0 = time.perf_counter()
            try:
                gate_blocked = False
                if spec.agent_id == "evidence" and provider and provider != "test-double" and required_fields:
                    output = _evidence_through_pipeline(blackboard, patient, required_fields)
                    gate_blocked = not output.get("safety_gate_passed", True)
                    status = COMPLETED
                    blackboard.write("CLINICAL_CLAIMS", output.get("claims", []), writer=spec.agent_id)
                else:
                    agent.run_lifecycle(blackboard)
                    contributions = blackboard.read("agent_contributions") or []
                    output = next(
                        (c["payload"] for c in reversed(contributions) if c["agent"] == agent.name),
                        None,
                    )
                    status = NO_DATA if _said_not_run(output) else COMPLETED

                elapsed_ms = round(getattr(agent, "execution_time_ms", 0.0) or ((time.perf_counter() - t0) * 1000.0), 2)
                if status in (COMPLETED, NO_DATA):
                    blackboard.mark_published(spec.publishes, writer=spec.agent_id)

                return {
                    "id": spec.agent_id,
                    "name": spec.name,
                    "plane": spec.plane.value,
                    "classification": getattr(agent, "classification", spec.plane.value),
                    "status": status,
                    "latency_ms": elapsed_ms,
                    "output": output,
                    "error": None,
                    "gate_blocked": gate_blocked,
                    "confidence": getattr(agent, "confidence", None),
                    "critical": spec.critical,
                    "retries": retries,
                }
            except NoModelConfigured:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return {
                    "id": spec.agent_id,
                    "name": spec.name,
                    "plane": spec.plane.value,
                    "classification": getattr(agent, "classification", spec.plane.value),
                    "status": NO_MODEL,
                    "latency_ms": elapsed_ms,
                    "output": None,
                    "error": "No language model is configured, so this agent did not run.",
                    "gate_blocked": False,
                    "confidence": None,
                    "critical": spec.critical,
                    "retries": retries,
                }
            except Exception as err:
                last_err = err
                if attempt + 1 < max_attempts:
                    retries += 1
                    if observability is not None:
                        observability.record_retry(spec.agent_id)
                    continue

        err_msg = f"{type(last_err).__name__}: {last_err}" if last_err else "Unknown execution error"
        blackboard.mark_invalid(spec.publishes, f"Upstream publisher '{spec.agent_id}' failed: {err_msg}")
        if observability is not None:
            observability.record_error(spec.plane.value, spec.agent_id, err_msg)

        return {
            "id": spec.agent_id,
            "name": spec.name,
            "plane": spec.plane.value,
            "classification": spec.plane.value,
            "status": FAILED,
            "latency_ms": 0.0,
            "output": None,
            "error": err_msg,
            "gate_blocked": False,
            "confidence": None,
            "critical": spec.critical,
            "retries": retries,
        }

    def execute_on_context(
        self,
        context: Any,
        provider: Optional[str],
        required_fields: Optional[Dict[str, Any]],
        missing_global_reason: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Executes all DAG waves against `context.blackboard`, recording wave metadata,
        events, observability, and run-scoped cryptographic provenance.
        """
        waves = self.compute_waves()
        context.dag_waves = waves
        blackboard = context.blackboard

        if missing_global_reason:
            records = []
            for wave_idx, wave in enumerate(waves):
                for aid in wave:
                    spec = self.spec_by_id[aid]
                    rec = {
                        "id": aid,
                        "name": spec.name,
                        "plane": spec.plane.value,
                        "classification": spec.plane.value,
                        "status": NOT_RUN_MISSING_DATA,
                        "latency_ms": 0.0,
                        "output": None,
                        "error": missing_global_reason,
                        "gate_blocked": False,
                        "confidence": None,
                        "critical": spec.critical,
                        "dag_wave": wave_idx,
                        "retries": 0,
                    }
                    records.append(rec)
                    context.agent_states[aid] = rec
            return records

        publishers_of: Dict[str, List[str]] = {}
        for s in self.specs:
            for pub in s.publishes:
                publishers_of.setdefault(pub, []).append(s.agent_id)

        results_by_id: Dict[str, Dict[str, Any]] = {}
        failed_or_blocked_agents: Set[str] = set()

        for wave_idx, wave in enumerate(waves):
            runnable: List[AgentSpec] = []
            for aid in wave:
                spec = self.spec_by_id[aid]
                missing_reqs: List[str] = []
                for req in spec.requires:
                    invalid_reason = blackboard.get_invalid_reason(req)
                    if invalid_reason:
                        missing_reqs.append(f"{req} ({invalid_reason})")
                        continue
                    pub_agents = publishers_of.get(req, [])
                    if pub_agents:
                        if all(pa in failed_or_blocked_agents for pa in pub_agents):
                            missing_reqs.append(f"{req} (upstream {pub_agents} failed/blocked)")
                    elif not blackboard.has_valid_artifact(req):
                        missing_reqs.append(f"{req} (missing from context)")

                if missing_reqs:
                    reason = f"Blocked due to unsatisfied mandatory DAG dependencies: {', '.join(missing_reqs)}"
                    blackboard.mark_invalid(spec.publishes, reason)
                    failed_or_blocked_agents.add(aid)
                    rec = {
                        "id": aid,
                        "name": spec.name,
                        "plane": spec.plane.value,
                        "classification": spec.plane.value,
                        "status": BLOCKED_MISSING_DEPENDENCY,
                        "latency_ms": 0.0,
                        "output": None,
                        "error": reason,
                        "gate_blocked": False,
                        "confidence": None,
                        "critical": spec.critical,
                        "dag_wave": wave_idx,
                        "retries": 0,
                    }
                    results_by_id[aid] = rec
                    context.agent_states[aid] = rec
                    if context.event_bus is not None:
                        context.event_bus.publish_event(
                            event_type=f"AGENT_{BLOCKED_MISSING_DEPENDENCY}",
                            plane=spec.plane.value,
                            agent_name=spec.name,
                            payload={"wave": wave_idx, "error": reason},
                        )
                    if context.provenance_ledger is not None:
                        context.provenance_ledger.record_step(
                            agent_id=aid,
                            plane=spec.plane.value,
                            action=f"dag_blocked:{aid}",
                            input_data={"requires": spec.requires, "wave": wave_idx},
                            output_data={"status": BLOCKED_MISSING_DEPENDENCY},
                            errors=[reason],
                        )
                else:
                    runnable.append(spec)

            if not runnable:
                continue

            if len(runnable) == 1 or self.max_workers == 1:
                wave_outputs = [
                    self._execute_single_agent(
                        runnable[0],
                        blackboard,
                        provider,
                        context.patient_twin,
                        required_fields,
                        context.observability,
                    )
                ]
            else:
                wave_outputs = []
                future_map = {}
                with ThreadPoolExecutor(max_workers=min(self.max_workers, len(runnable))) as pool:
                    for spec in runnable:
                        fut = pool.submit(
                            self._execute_single_agent,
                            spec,
                            blackboard,
                            provider,
                            context.patient_twin,
                            required_fields,
                            context.observability,
                        )
                        future_map[fut] = spec.agent_id
                    for fut in as_completed(future_map):
                        wave_outputs.append(fut.result())
                # Sort deterministically by declaration order within the wave
                order_index = {s.agent_id: idx for idx, s in enumerate(runnable)}
                wave_outputs.sort(key=lambda r: order_index[r["id"]])

            for rec in wave_outputs:
                aid = rec["id"]
                rec["dag_wave"] = wave_idx
                results_by_id[aid] = rec
                context.agent_states[aid] = rec
                if rec["status"] == FAILED:
                    failed_or_blocked_agents.add(aid)

                if context.observability is not None:
                    context.observability.record_agent_latency(rec["plane"], rec["latency_ms"])
                if context.event_bus is not None:
                    context.event_bus.publish_event(
                        event_type=f"AGENT_{rec['status']}",
                        plane=rec["plane"],
                        agent_name=rec["name"],
                        payload={"wave": wave_idx, "latency_ms": rec["latency_ms"], "error": rec["error"], "retries": rec["retries"]},
                    )
                if context.provenance_ledger is not None:
                    context.provenance_ledger.record_step(
                        agent_id=aid,
                        plane=rec["plane"],
                        action=f"execute_agent:{aid}",
                        input_data={"requires": self.spec_by_id[aid].requires, "wave": wave_idx},
                        output_data={"status": rec["status"], "publishes": self.spec_by_id[aid].publishes},
                        errors=[rec["error"]] if rec["error"] and rec["status"] == FAILED else None,
                    )

        ordered_ids = [aid for wave in waves for aid in wave]
        return [results_by_id[aid] for aid in ordered_ids]
