"""
Experiment Manifest Contract Schema v1.0 for PERSEPHONE OS v2.0.
Captures verified inputs, dynamic git commit and lockfile hashes, model versions,
deterministic baseline outputs for replay comparison, and SHA-256 cryptographic seal.
"""
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
import hashlib
import json
import math
import platform
import sys
import time

from backend.python.compute.os.provenance import resolve_dependency_lock_sha256, resolve_git_commit


def canonical_json_bytes(obj: Any) -> bytes:
    """RFC-8785-style cross-language JSON canonicalization (normalizes 0.0 -> 0 across Python & JS)."""
    def _norm(val: Any) -> Any:
        if isinstance(val, dict):
            return {str(k): _norm(v) for k, v in val.items()}
        if isinstance(val, (list, tuple)):
            return [_norm(v) for v in val]
        if isinstance(val, float) and not isinstance(val, bool) and math.isfinite(val) and val.is_integer():
            return int(val)
        return val

    return json.dumps(_norm(obj), sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


@dataclass
class ExperimentManifestContract:
    experiment_id: str
    case_id: str
    run_id: str
    patient_twin_hash: str
    input_hash: str
    runtime_seed: int = 42
    solver_name: str = "RK4_LOTKA_VOLTERRA_SANDBOX"
    solver_tolerance: float = 1e-6
    agent_executions: List[Dict[str, Any]] = field(default_factory=list)
    evidence_sources: List[str] = field(default_factory=list)
    governance_decision: Dict[str, Any] = field(default_factory=dict)
    case_snapshot: Dict[str, Any] = field(default_factory=dict)
    baseline_outputs: Dict[str, Any] = field(default_factory=dict)
    non_deterministic_archive: List[Dict[str, Any]] = field(default_factory=list)
    provenance_merkle_root: Optional[str] = None
    manifest_version: str = "1.0"
    os_version: str = "PERSEPHONE OS v2.0"
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    def build_manifest(self) -> Dict[str, Any]:
        manifest_body = {
            "manifest_version": self.manifest_version,
            "manifest_schema_version": self.manifest_version,
            "os_version": self.os_version,
            "experiment_id": self.experiment_id,
            "timestamp": self.timestamp,
            "case": {
                "case_id": self.case_id,
                "run_id": self.run_id,
                "patient_twin_hash": self.patient_twin_hash,
                "input_hash": self.input_hash,
                "case_snapshot": self.case_snapshot,
            },
            "environment": {
                "python_version": sys.version.split()[0],
                "platform": platform.platform(),
                "processor": platform.processor() or "x86_64",
                "git_commit": resolve_git_commit(),
                "dependency_lock_hash": resolve_dependency_lock_sha256(),
            },
            "models": {
                "cair_runtime": "cair-v2.0",
                "calibration_model": "ias-empirical-bayes-v2",
                "rl_policy_checkpoint": None,
            },
            "runtime": {
                "random_seed": self.runtime_seed,
                "solver": self.solver_name,
                "solver_tolerance": self.solver_tolerance,
            },
            "random_seeds": {
                "numpy_seed": self.runtime_seed,
                "python_seed": self.runtime_seed,
            },
            "agents": self.agent_executions,
            "evidence": {
                "source_versions": list(self.evidence_sources),
                "retrieval_timestamp": self.timestamp,
            },
            "provenance": {
                "merkle_root": self.provenance_merkle_root,
            },
            "baseline_outputs": self.baseline_outputs,
            "non_deterministic_archive": self.non_deterministic_archive,
            "governance": self.governance_decision,
        }

        canonical_bytes = canonical_json_bytes(manifest_body)
        sha256_seal = hashlib.sha256(canonical_bytes).hexdigest()

        manifest_body["seal_sha256"] = sha256_seal
        manifest_body["integrity"] = {
            "sha256_seal": sha256_seal,
            "verification_status": "SEALED_VALID",
        }
        return manifest_body
