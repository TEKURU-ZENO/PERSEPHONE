"""
Provenance Ledger Module for PERSEPHONE OS v2.0.
Maintains run-isolated cryptographic Merkle hash chains ("Why do we believe it?").
Guarantees that concurrent executions never share or contaminate parent hashes.
"""
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path


@dataclass
class ProvenanceEntry:
    sequence_index: int
    parent_hash: Optional[str]
    run_id: str
    agent_id: str
    plane: str
    action: str
    input_hash: str
    output_hash: str
    timestamp: str
    provenance_hash: str
    evidence_sources: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    code_commit: str = "UNKNOWN"
    environment_python: str = field(default_factory=lambda: sys.version.split()[0])

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sequence_index": self.sequence_index,
            "parent_hash": self.parent_hash,
            "run_id": self.run_id,
            "agent_id": self.agent_id,
            "plane": self.plane,
            "action": self.action,
            "claim": self.action,
            "input_hash": self.input_hash,
            "output_hash": self.output_hash,
            "timestamp": self.timestamp,
            "provenance_hash": self.provenance_hash,
            "evidence_sources": list(self.evidence_sources),
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "code_commit": self.code_commit,
            "environment_python": self.environment_python,
        }


_CACHED_GIT_COMMIT: Optional[str] = None
_CACHED_LOCK_SHA256: Optional[str] = None


def resolve_git_commit() -> str:
    global _CACHED_GIT_COMMIT
    if _CACHED_GIT_COMMIT is not None:
        return _CACHED_GIT_COMMIT
    env_commit = os.environ.get("PERSEPHONE_GIT_COMMIT")
    if env_commit:
        _CACHED_GIT_COMMIT = env_commit.strip()
        return _CACHED_GIT_COMMIT
    try:
        root = Path(__file__).resolve().parents[4]
        out = subprocess.check_output(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=str(root),
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        _CACHED_GIT_COMMIT = out.decode("utf-8").strip() or "UNTRACKED"
    except Exception:
        _CACHED_GIT_COMMIT = "UNTRACKED"
    return _CACHED_GIT_COMMIT


def resolve_dependency_lock_sha256() -> str:
    global _CACHED_LOCK_SHA256
    if _CACHED_LOCK_SHA256 is not None:
        return _CACHED_LOCK_SHA256
    root = Path(__file__).resolve().parents[4]
    lock_path = root / "backend" / "python" / "requirements.lock"
    if lock_path.is_file():
        _CACHED_LOCK_SHA256 = hashlib.sha256(lock_path.read_bytes()).hexdigest()
    else:
        _CACHED_LOCK_SHA256 = "LOCKFILE_MISSING"
    return _CACHED_LOCK_SHA256


class ProvenanceLedger:
    """
    Run-Isolated Cryptographic Provenance Ledger for PERSEPHONE OS.
    Maintains an independent causal Merkle chain per `run_id` so concurrent cases
    can never contaminate one another's parent links or integrity proofs.
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(ProvenanceLedger, cls).__new__(cls)
                cls._instance._entries: List[ProvenanceEntry] = []
                cls._instance._chains: Dict[str, List[ProvenanceEntry]] = {}
            return cls._instance

    def record_entry(
        self,
        agent_name: str,
        action: str,
        input_data: Any,
        output_data: Any,
        parent_hash: Optional[str] = None,
        run_id: str = "RUN-DEFAULT",
        plane: str = "PATIENT",
        evidence_sources: Optional[List[str]] = None,
        warnings: Optional[List[str]] = None,
        errors: Optional[List[str]] = None,
    ) -> str:
        """
        Records a causal provenance entry scoped to `run_id` and returns its SHA-256 hash.
        """
        commit = resolve_git_commit()
        with self._lock:
            in_bytes = json.dumps(input_data, sort_keys=True, default=str).encode("utf-8")
            out_bytes = json.dumps(output_data, sort_keys=True, default=str).encode("utf-8")
            input_hash = hashlib.sha256(in_bytes).hexdigest()
            output_hash = hashlib.sha256(out_bytes).hexdigest()

            run_chain = self._chains.setdefault(run_id, [])
            seq_index = len(run_chain)
            timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

            block_data = f"{run_id}|{seq_index}|{parent_hash}|{agent_name}|{action}|{input_hash}|{output_hash}"
            prov_hash = hashlib.sha256(block_data.encode("utf-8")).hexdigest()

            entry = ProvenanceEntry(
                sequence_index=seq_index,
                parent_hash=parent_hash,
                run_id=run_id,
                agent_id=agent_name,
                plane=plane,
                action=action,
                input_hash=input_hash,
                output_hash=output_hash,
                timestamp=timestamp,
                provenance_hash=prov_hash,
                evidence_sources=list(evidence_sources or []),
                warnings=list(warnings or []),
                errors=list(errors or []),
                code_commit=commit,
            )

            self._entries.append(entry)
            run_chain.append(entry)
            return prov_hash

    def record_step(
        self,
        run_id: str,
        agent_id: str,
        plane: str,
        claim: str,
        input_data: Any,
        output_data: Any,
        evidence_sources: Optional[List[str]] = None,
        warnings: Optional[List[str]] = None,
        errors: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Appends a verified computation step strictly to `run_id`'s own provenance chain
        (never selecting a parent from another concurrent run).
        """
        with self._lock:
            run_chain = self._chains.get(run_id, [])
            parent_hash = run_chain[-1].provenance_hash if run_chain else None

        prov_hash = self.record_entry(
            agent_name=agent_id,
            action=claim,
            input_data=input_data,
            output_data=output_data,
            parent_hash=parent_hash,
            run_id=run_id,
            plane=plane,
            evidence_sources=evidence_sources,
            warnings=warnings,
            errors=errors,
        )
        with self._lock:
            seq_idx = len(self._chains.get(run_id, [])) - 1
        return {
            "sequence_index": seq_idx,
            "run_id": run_id,
            "agent_id": agent_id,
            "plane": plane,
            "claim": claim,
            "parent_hash": parent_hash,
            "provenance_hash": prov_hash,
        }

    def get_chain(self, run_id: str = None) -> List[Dict[str, Any]]:
        """Returns the causal provenance chain for `run_id`, or all entries if omitted."""
        with self._lock:
            if run_id is not None:
                return [e.to_dict() for e in self._chains.get(run_id, [])]
            return [e.to_dict() for e in self._entries]

    @staticmethod
    def _verify_single_run_entries(entries: List[ProvenanceEntry]) -> Dict[str, Any]:
        if not entries:
            return {"valid": True, "entry_count": 0, "entries_checked": 0, "status": "EMPTY_CHAIN"}

        expected_parent = None
        for i, entry in enumerate(entries):
            if i == 0:
                if entry.parent_hash is not None:
                    return {
                        "valid": False,
                        "tampered_index": 0,
                        "run_id": entry.run_id,
                        "entry_count": len(entries),
                        "reason": f"Genesis block for run {entry.run_id} must have parent_hash=None, got {entry.parent_hash}",
                    }
            else:
                if entry.parent_hash != expected_parent:
                    return {
                        "valid": False,
                        "tampered_index": i,
                        "run_id": entry.run_id,
                        "entry_count": len(entries),
                        "reason": f"Parent hash broken at block {i} in run {entry.run_id}: expected {expected_parent}, got {entry.parent_hash}",
                    }

            block_data = (
                f"{entry.run_id}|{entry.sequence_index}|{entry.parent_hash}|"
                f"{entry.agent_id}|{entry.action}|{entry.input_hash}|{entry.output_hash}"
            )
            computed_hash = hashlib.sha256(block_data.encode("utf-8")).hexdigest()
            if computed_hash != entry.provenance_hash:
                return {
                    "valid": False,
                    "tampered_index": i,
                    "run_id": entry.run_id,
                    "entry_count": len(entries),
                    "reason": f"Cryptographic digest mismatch at block {i} in run {entry.run_id}: block tampered",
                }
            expected_parent = entry.provenance_hash

        return {
            "valid": True,
            "run_id": entries[0].run_id,
            "entry_count": len(entries),
            "entries_checked": len(entries),
            "merkle_root": entries[-1].provenance_hash,
            "status": "CRYPTOGRAPHICALLY_VERIFIED",
        }

    def verify_chain_integrity(self, run_id: str = None) -> Dict[str, Any]:
        """
        Verifies cryptographic hash integrity for a specific `run_id` chain,
        or across every recorded `run_id` chain independently if `run_id` is None.
        """
        with self._lock:
            if run_id is not None:
                target_entries = [e for e in self._entries if e.run_id == run_id]
                return self._verify_single_run_entries(target_entries)
            all_entries = list(self._entries)

        if not all_entries:
            return {"valid": True, "entry_count": 0, "entries_checked": 0, "status": "EMPTY_CHAIN"}

        grouped: Dict[str, List[ProvenanceEntry]] = {}
        for entry in all_entries:
            grouped.setdefault(entry.run_id, []).append(entry)

        roots: Dict[str, str] = {}
        checked = 0
        for rid, run_entries in grouped.items():
            res = self._verify_single_run_entries(run_entries)
            if not res["valid"]:
                return res
            checked += res["entries_checked"]
            if res.get("merkle_root"):
                roots[rid] = res["merkle_root"]

        combined_root = hashlib.sha256(json.dumps(roots, sort_keys=True).encode("utf-8")).hexdigest()
        single_root = next(iter(roots.values())) if len(roots) == 1 else combined_root
        return {
            "valid": True,
            "entry_count": len(all_entries),
            "entries_checked": checked,
            "runs_verified": len(grouped),
            "merkle_root": single_root,
            "run_merkle_roots": roots,
            "status": "CRYPTOGRAPHICALLY_VERIFIED",
        }

    def clear(self, run_id: Optional[str] = None) -> None:
        with self._lock:
            if run_id is None:
                self._entries.clear()
                self._chains.clear()
            else:
                self._chains.pop(run_id, None)
                self._entries = [e for e in self._entries if e.run_id != run_id]
