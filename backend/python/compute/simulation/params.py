"""
PERSEPHONE Central Model Parameter Loader & Provenance Gate.

Separates sandbox mechanistic simulation assumptions (`research/model_params.json`)
from empirically calibrated patient-specific parameters (`research/parameter-registry.json`).
Assumed parameters are strictly barred from silent substitution as measured patient predictions.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any, Dict, Optional

from backend.python.compute.common.provenance_contract import (
    EpistemicClass,
    ProvenanceViolationError,
)


def _find_repo_root() -> str:
    curr = os.path.abspath(os.path.dirname(__file__))
    while curr:
        if os.path.exists(os.path.join(curr, "research", "model_params.json")):
            return curr
        parent = os.path.dirname(curr)
        if parent == curr:
            break
        curr = parent
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))


REPO_ROOT = _find_repo_root()
PARAMS_JSON_PATH = os.path.join(REPO_ROOT, "research", "model_params.json")
REGISTRY_JSON_PATH = os.path.join(REPO_ROOT, "research", "parameter-registry.json")
MIN_SERIAL_OBSERVATIONS_FOR_CALIBRATION = 3


@lru_cache(maxsize=1)
def load_model_params() -> Dict[str, Dict[str, Any]]:
    """Loads full sandbox parameter dictionary from research/model_params.json."""
    if os.path.exists(PARAMS_JSON_PATH):
        with open(PARAMS_JSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "alpha1": {"value": 0.08, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "alpha2": {"value": 0.045, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "K": {"value": 200.0, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "ES": {"value": 0.16, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "ER": {"value": 0.015, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "ke": {"value": 0.15, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "beta": {"value": 0.25, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "gamma": {"value": 0.10, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "aSR": {"value": 1.0, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
        "aRS": {"value": 1.0, "source_type": "assumed", "sandbox_simulation_only": True, "allow_patient_prediction": False},
    }


@lru_cache(maxsize=1)
def load_parameter_registry() -> Dict[str, Any]:
    """Loads the authoritative parameter registry separating empirical priors from sandbox assumptions."""
    if os.path.exists(REGISTRY_JSON_PATH):
        with open(REGISTRY_JSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"empirically_estimated_population_priors": {}, "sandbox_assumed_parameters": load_model_params()}


def get_default_model_params() -> Dict[str, float]:
    """
    Returns flat numerical parameter defaults strictly for SANDBOX_SIMULATION_HYPOTHESIS runs.
    Callers presenting clinical forecasts must call `require_calibrated_patient_params` instead.
    """
    raw = load_model_params()
    return {k: float(v["value"]) for k, v in raw.items()}


def get_parameter_provenance(user_overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """Returns parameter-level provenance explicitly distinguishing sandbox assumptions from calibrated fits."""
    raw = load_model_params()
    overrides = user_overrides or {}
    out: Dict[str, Dict[str, Any]] = {}
    for k, meta in raw.items():
        if k in overrides and overrides[k] is not None:
            is_calibrated = bool(overrides.get("_calibrated_from_serial_data"))
            out[k] = {
                "value": float(overrides[k]),
                "source_type": "patient_serial_fit" if is_calibrated else "caller_override",
                "epistemic_class": (
                    EpistemicClass.MODEL_DERIVED_ESTIMATE.value
                    if is_calibrated
                    else EpistemicClass.SANDBOX_SIMULATION_HYPOTHESIS.value
                ),
                "allow_patient_prediction": is_calibrated,
            }
        else:
            out[k] = {
                "value": float(meta["value"]),
                "source_type": meta.get("source_type", "assumed"),
                "epistemic_class": meta.get("epistemic_class", EpistemicClass.SANDBOX_SIMULATION_HYPOTHESIS.value),
                "allow_patient_prediction": bool(meta.get("allow_patient_prediction", False)),
            }
    return out


def require_calibrated_patient_params(
    calibrated_params: Optional[Dict[str, Any]],
    n_serial_observations: int,
) -> Dict[str, float]:
    """
    Enforces the scientific contract that assumed biological parameters can NEVER silently
    become patient-specific clinical predictions. Requires >= 3 serial longitudinal observations
    and an explicit patient calibration flag.
    """
    if n_serial_observations < MIN_SERIAL_OBSERVATIONS_FOR_CALIBRATION:
        raise ProvenanceViolationError(
            f"Cannot estimate patient-specific tumour dynamics or resistant clone fraction from "
            f"{n_serial_observations} observation(s); at least {MIN_SERIAL_OBSERVATIONS_FOR_CALIBRATION} "
            f"serial measurements are required."
        )
    if not isinstance(calibrated_params, dict) or not calibrated_params.get("_calibrated_from_serial_data"):
        raise ProvenanceViolationError(
            "Assumed ODE parameters from research/model_params.json are restricted to "
            "SANDBOX_SIMULATION_HYPOTHESIS and cannot be used for patient-specific clinical predictions."
        )
    required_keys = ("alpha1", "K")
    missing = [k for k in required_keys if calibrated_params.get(k) is None]
    if missing:
        raise ProvenanceViolationError(f"Calibrated patient parameter set missing required fitted keys: {missing}")
    return {k: float(v) for k, v in calibrated_params.items() if not str(k).startswith("_") and isinstance(v, (int, float))}
