"""
Honest Case Replay Engine for PERSEPHONE OS v2.0.

Reloads exact original inputs, verifies cryptographic manifest seals and input hashes,
re-executes deterministic scientific components (ODE trajectory solver and authoritative
governance engine), compares replayed outputs against stored baselines, computes actual
RMSE and max deviation, and FAILS (`reproducible=False`) on any divergence or tampering.
"""
from typing import Dict, List, Any, Optional
import hashlib
import json
import math
import time
from backend.python.compute.common.models.patient import PatientTwin
from backend.python.compute.os.contracts.manifest import canonical_json_bytes
from backend.python.compute.os.manifest import ExperimentManifestEngine
from backend.python.compute.simulation.core.simulator import simulate_trajectory


class CaseReplayEngine:
    """
    Executes true deterministic case replays and detects mathematical, input,
    provenance, or governance divergence.
    """

    RMSE_THRESHOLD = 1e-4

    @classmethod
    def replay_case(cls, manifest_data: Dict[str, Any], raw_inputs: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        start = time.perf_counter()
        if not isinstance(manifest_data, dict):
            raise ValueError("Replay requires a valid ExperimentManifest dictionary.")

        exp_id = manifest_data.get("experiment_id", "EXP-UNKNOWN")
        case_info = manifest_data.get("case", {})
        case_id = case_info.get("case_id")
        snapshot = case_info.get("case_snapshot") or {}

        # 1. Verify cryptographic seal on the manifest
        seal_check = ExperimentManifestEngine.verify_manifest(manifest_data)
        seal_valid = bool(seal_check["valid"])

        # 2. Resolve patient & verify input hash equivalence if raw_inputs were provided
        snapshot_patient = snapshot.get("patient") or {}
        supplied_patient = None
        if isinstance(raw_inputs, dict):
            supplied_patient = raw_inputs.get("patient") or raw_inputs.get("case")

        patient = supplied_patient if isinstance(supplied_patient, dict) and supplied_patient else snapshot_patient
        if not patient or patient.get("id") in (None, ""):
            raise ValueError("Replay input lacks a valid patient case record.")

        computed_patient_hash = hashlib.sha256(canonical_json_bytes(patient)).hexdigest()
        recorded_patient_hash = case_info.get("patient_twin_hash")
        input_hash_matched = bool(recorded_patient_hash) and (computed_patient_hash == recorded_patient_hash)

        drug = (
            (raw_inputs.get("drug") if isinstance(raw_inputs, dict) else None)
            or snapshot.get("drug")
            or patient.get("proposedDrug")
        )

        # 3. Re-execute deterministic ODE simulation and compare against stored baseline
        baseline = manifest_data.get("baseline_outputs") or {}
        strategy = str(baseline.get("strategy") or snapshot.get("strategy") or "mtd")
        duration = int(baseline.get("duration") or snapshot.get("duration") or 90)
        mtd_dose = float(baseline.get("mtd_dose") or snapshot.get("mtdDose") or 10.0)

        p_twin = PatientTwin(
            patient_id=str(patient.get("id")),
            name=patient.get("name"),
            stage=str(patient.get("stage") or ""),
            diagnosis=str(patient.get("cancer_type") or patient.get("diagnosis") or ""),
            variants=patient.get("variants", []),
            clinical_metrics=patient.get("labs", {}),
            model_params=patient.get("modelParams") or patient.get("model_params"),
        )
        sim_res = simulate_trajectory(p_twin, strategy, {"duration": duration, "mtdDose": mtd_dose})
        replayed_volumes = [round(float(pt["totalVolume"]), 8) for pt in sim_res.timeline]
        replayed_ttp = float(sim_res.time_to_progression)

        baseline_volumes = baseline.get("trajectory_volumes")
        baseline_ttp = baseline.get("ttp_days")
        divergence_reasons: List[str] = []

        if not isinstance(baseline_volumes, list) or len(baseline_volumes) == 0:
            rmse_sim = float("inf")
            max_delta = float("inf")
            trajectory_passed = False
            divergence_reasons.append("Manifest lacks stored baseline trajectory_volumes.")
        elif len(baseline_volumes) != len(replayed_volumes):
            rmse_sim = float("inf")
            max_delta = float("inf")
            trajectory_passed = False
            divergence_reasons.append(
                f"Trajectory length mismatch: baseline={len(baseline_volumes)}, replayed={len(replayed_volumes)}."
            )
        else:
            sq_diffs = [(float(a) - float(b)) ** 2 for a, b in zip(replayed_volumes, baseline_volumes)]
            abs_diffs = [abs(float(a) - float(b)) for a, b in zip(replayed_volumes, baseline_volumes)]
            rmse_sim = math.sqrt(sum(sq_diffs) / len(sq_diffs))
            max_delta = max(abs_diffs) if abs_diffs else 0.0
            if baseline_ttp is None:
                ttp_diff = float("inf")
                trajectory_passed = False
                divergence_reasons.append("Manifest lacks required baseline ttp_days.")
            else:
                ttp_diff = abs(replayed_ttp - float(baseline_ttp))
                trajectory_passed = (rmse_sim < cls.RMSE_THRESHOLD) and (ttp_diff < cls.RMSE_THRESHOLD)
                if not trajectory_passed:
                    divergence_reasons.append(
                        f"Trajectory divergence: RMSE={rmse_sim:.6g}, max_delta={max_delta:.6g}, dTTP={ttp_diff:.6g}."
                    )

        # 4. Re-execute authoritative deterministic governance and compare against stored verdict
        from backend.python.compute.os.kernel import PersephoneKernel
        replayed_gov = PersephoneKernel.evaluate_authoritative_governance(
            patient=patient,
            drug=drug,
            blackboard=None,
            agent_executions=manifest_data.get("agents") or [],
        ).to_dict()

        gov_manifest = manifest_data.get("governance") or {}
        original_verdict = gov_manifest.get("decision_status") or gov_manifest.get("status")
        original_abstain_code = gov_manifest.get("abstention_code") or gov_manifest.get("abstention_reason")
        replayed_verdict = replayed_gov["decision_status"]
        replayed_abstain_code = replayed_gov["abstention_code"]

        decision_match = (original_verdict == replayed_verdict) and (original_abstain_code == replayed_abstain_code)
        if not decision_match:
            divergence_reasons.append(
                f"Governance decision mismatch: original=({original_verdict}, {original_abstain_code}) vs "
                f"replayed=({replayed_verdict}, {replayed_abstain_code})."
            )

        if not seal_valid:
            divergence_reasons.append("Manifest SHA-256 cryptographic seal verification failed.")
        if not recorded_patient_hash:
            divergence_reasons.append("Manifest lacks required patient_twin_hash.")
        elif not input_hash_matched:
            divergence_reasons.append("Supplied patient input SHA-256 does not match manifest patient_twin_hash.")

        provenance_matched = bool(seal_valid and input_hash_matched)
        reproducible = bool(seal_valid and input_hash_matched and trajectory_passed and decision_match and provenance_matched)
        elapsed = round((time.perf_counter() - start) * 1000.0, 2)

        finite_rmse = round(rmse_sim, 6) if math.isfinite(rmse_sim) else None
        finite_delta = round(max_delta, 6) if math.isfinite(max_delta) else None

        return {
            "experiment_id": exp_id,
            "case_id": case_id,
            "replay_run_id": f"REPLAY-{int(time.time()*1000)}",
            "reproducible": reproducible,
            "divergence_reasons": divergence_reasons,
            "scientific_divergence": {
                "trajectory_rmse": finite_rmse,
                "max_delta": finite_delta,
                "divergence_detected": not trajectory_passed,
            },
            "scientific_parity": {
                "passed": trajectory_passed,
                "rmse": finite_rmse if finite_rmse is not None else 999.0,
                "threshold": cls.RMSE_THRESHOLD,
                "replayed_ttp_days": replayed_ttp,
                "baseline_ttp_days": baseline_ttp,
                "replayed_strategy": strategy,
            },
            "provenance_equivalence": provenance_matched,
            "provenance_parity": {
                "matched": provenance_matched,
                "manifest_seal_valid": seal_valid,
                "input_hash_matched": input_hash_matched,
                "merkle_root": (manifest_data.get("provenance") or {}).get("merkle_root"),
                "evidence_sources_count": len(manifest_data.get("evidence", {}).get("source_versions", [])),
            },
            "decision_agreement": decision_match,
            "decision_parity": {
                "matched": decision_match,
                "original_verdict": original_verdict,
                "original_abstention_code": original_abstain_code,
                "replayed_safety_status": replayed_verdict,
                "replayed_abstention_code": replayed_abstain_code,
            },
            "non_deterministic_components_archived": len(manifest_data.get("non_deterministic_archive") or []),
            "status": "REPLAY_VERIFIED" if reproducible else "REPLAY_DIVERGENCE_DETECTED",
            "replay_time_ms": elapsed,
        }

    @classmethod
    def replay(cls, manifest_data: Dict[str, Any], raw_inputs: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Alias for replay_case."""
        return cls.replay_case(manifest_data, raw_inputs)
