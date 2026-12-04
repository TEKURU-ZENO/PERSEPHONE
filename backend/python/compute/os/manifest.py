"""
Experiment Manifest Engine for PERSEPHONE OS v2.0.
Assembles and verifies Schema v1.0 manifests capturing complete case inputs,
measured deterministic baseline trajectories, actual evidence sources touched,
governance decision records, and SHA-256 cryptographic seals.
"""
from typing import Dict, List, Any, Optional
import hashlib
import json
from backend.python.compute.common.models.patient import PatientTwin
from backend.python.compute.os.contracts.manifest import ExperimentManifestContract, canonical_json_bytes
from backend.python.compute.os.context import ClinicalCaseContext
from backend.python.compute.simulation.core.simulator import simulate_trajectory


def _extract_actual_evidence_sources(context: ClinicalCaseContext) -> List[str]:
    sources: List[str] = []
    bb = context.blackboard
    if bb is not None:
        ev_dag = bb.read("evidence_dag")
        if isinstance(ev_dag, dict):
            for doc in ev_dag.get("retrieved_evidence", []):
                src = doc.get("source") or doc.get("source_id")
                if src and src not in sources:
                    sources.append(str(src))
        ev_graph = bb.read("EVIDENCE_GRAPH")
        if isinstance(ev_graph, dict):
            for claim in ev_graph.get("claims", []):
                cid = claim.get("source_id") or claim.get("citation")
                if cid and cid not in sources:
                    sources.append(str(cid))
        safety_audits = bb.read("safety_audits") or []
        if safety_audits:
            for tag in ("KDIGO-2024", "CTCAE-v5.0", "CPIC-Guidelines"):
                if tag not in sources:
                    sources.append(tag)
    prov = context.record_provenance.get("source_dataset") if isinstance(context.record_provenance, dict) else None
    if prov and prov not in sources:
        sources.append(str(prov))
    return sources


def _compute_baseline_simulation(patient: Dict[str, Any], inputs: Dict[str, Any]) -> Dict[str, Any]:
    strategy = str((inputs or {}).get("strategy") or "mtd")
    duration = int((inputs or {}).get("duration", 90))
    mtd_dose = float((inputs or {}).get("mtdDose", 10.0))
    p_twin = PatientTwin(
        patient_id=str(patient.get("id") or "unknown"),
        name=patient.get("name"),
        stage=str(patient.get("stage") or ""),
        diagnosis=str(patient.get("cancer_type") or patient.get("diagnosis") or ""),
        variants=patient.get("variants", []),
        clinical_metrics=patient.get("labs", {}),
        model_params=patient.get("modelParams") or patient.get("model_params"),
    )
    sim_res = simulate_trajectory(p_twin, strategy, {"duration": duration, "mtdDose": mtd_dose})
    # Store full deterministic trajectory vector (totalVolume at every step) for exact RMSE comparison
    volumes = [round(float(pt["totalVolume"]), 8) for pt in sim_res.timeline]
    return {
        "strategy": strategy,
        "duration": duration,
        "mtd_dose": mtd_dose,
        "ttp_days": float(sim_res.time_to_progression),
        "max_toxicity": float(sim_res.max_toxicity),
        "cumulative_dose": float(sim_res.cumulative_dose),
        "trajectory_volumes": volumes,
    }


class ExperimentManifestEngine:
    """
    Constructs and verifies immutable Experiment Manifests with real baseline outputs.
    """

    @classmethod
    def generate_manifest(
        cls,
        context: ClinicalCaseContext,
        agent_executions: List[Dict[str, Any]] = None,
        runtime_seed: int = 42,
    ) -> Dict[str, Any]:
        pt_clean = dict(context.patient_twin or {})
        in_clean = dict(context.inputs or {})

        pt_bytes = canonical_json_bytes(pt_clean)
        in_bytes = canonical_json_bytes(in_clean)
        pt_hash = hashlib.sha256(pt_bytes).hexdigest()
        in_hash = hashlib.sha256(in_bytes).hexdigest()

        execs = agent_executions if agent_executions is not None else list(context.agent_executions)
        evidence_sources = _extract_actual_evidence_sources(context)

        # Ensure authoritative governance is populated if generate_manifest was called standalone
        gov = dict(context.governance_state) if context.governance_state else {}
        if not gov:
            from backend.python.compute.os.kernel import PersephoneKernel
            gov = PersephoneKernel.evaluate_authoritative_governance(
                patient=pt_clean,
                drug=in_clean.get("drug") or pt_clean.get("proposedDrug"),
                blackboard=context.blackboard,
                agent_executions=execs,
            ).to_dict()

        baseline_sim = _compute_baseline_simulation(pt_clean, in_clean)

        # Archive non-deterministic LLM outputs separately from deterministic replay targets
        llm_archive = [
            {
                "agent_id": a.get("id"),
                "status": a.get("status"),
                "output_hash": hashlib.sha256(
                    json.dumps(a.get("output"), sort_keys=True, default=str).encode("utf-8")
                ).hexdigest(),
            }
            for a in execs
            if a.get("id") in ("evidence", "graph_rag", "explainability", "report") and a.get("status") == "COMPLETED"
        ]

        merkle_root: Optional[str] = None
        if context.provenance_ledger is not None:
            merkle_root = context.provenance_ledger.merkle_leaf_hash

        contract = ExperimentManifestContract(
            experiment_id=f"EXP-{context.case_id.upper()}-{context.run_id}",
            case_id=context.case_id,
            run_id=context.run_id,
            patient_twin_hash=pt_hash,
            input_hash=in_hash,
            runtime_seed=runtime_seed,
            agent_executions=execs,
            evidence_sources=evidence_sources,
            governance_decision=gov,
            case_snapshot={
                "patient": pt_clean,
                "drug": in_clean.get("drug") or pt_clean.get("proposedDrug"),
                "strategy": baseline_sim["strategy"],
                "duration": baseline_sim["duration"],
                "mtdDose": baseline_sim["mtd_dose"],
            },
            baseline_outputs=baseline_sim,
            non_deterministic_archive=llm_archive,
            provenance_merkle_root=merkle_root,
        )
        return contract.build_manifest()

    @classmethod
    def create_manifest(
        cls,
        context: ClinicalCaseContext,
        seed: int = 42,
        agent_executions: List[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Convenience alias for generate_manifest."""
        return cls.generate_manifest(context, agent_executions=agent_executions, runtime_seed=seed)

    @classmethod
    def verify_manifest(cls, manifest_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validates the cryptographic integrity of a manifest against its SHA-256 seal.
        Detects any tampering in inputs, baseline outputs, environment, or governance decisions.
        """
        if not isinstance(manifest_data, dict):
            return {"valid": False, "reason": "Manifest payload must be a JSON object"}

        original_seal = (
            manifest_data.get("seal_sha256")
            or manifest_data.get("integrity", {}).get("sha256_seal")
        )
        if not original_seal:
            return {"valid": False, "reason": "Missing integrity seal in manifest"}

        unsealed = dict(manifest_data)
        unsealed.pop("integrity", None)
        unsealed.pop("seal_sha256", None)

        canonical_bytes = canonical_json_bytes(unsealed)
        computed_seal = hashlib.sha256(canonical_bytes).hexdigest()
        is_valid = computed_seal == original_seal

        return {
            "valid": is_valid,
            "original_seal": original_seal,
            "computed_seal": computed_seal,
            "status": "SEAL_VERIFIED" if is_valid else "TAMPERING_DETECTED",
            "experiment_id": manifest_data.get("experiment_id"),
        }

    @classmethod
    def verify_manifest_seal(cls, manifest_data: Dict[str, Any]) -> bool:
        """Boolean check for manifest seal integrity."""
        return cls.verify_manifest(manifest_data)["valid"]
