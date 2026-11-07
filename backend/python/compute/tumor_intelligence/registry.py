"""
backend/python/compute/tumor_intelligence/registry.py

Service layer for the Tumor Intelligence API. If a model is missing, training starts in a background
thread (fetching data as needed) and callers receive a "training" status to poll.
"""

from __future__ import annotations

import json
import threading
from typing import Dict, List, Optional

import joblib
import numpy as np
import sklearn

from backend.python.compute.tumor_intelligence.datasets import WDBC, ensure_ias_dataset
from backend.python.compute.tumor_intelligence.intensity_model import (
    DAYS_PER_YEAR,
    PatientSeries,
    PopulationPrior,
    cumulative_on_days,
    fit_patient,
    floor_now,
    horizon_bin,
    rollout,
)
from backend.python.compute.tumor_intelligence.malignancy_model import classify
from backend.python.compute.tumor_intelligence.trainer import (
    INTENSITY_ARTIFACT,
    MALIGNANCY_ARTIFACT,
    load_ias_cohort,
    train_intensity,
    train_malignancy,
)

RESEARCH_NOTICE = "Research use only. Not a diagnosis or a treatment recommendation."
INTENSITY_SCOPE = "Prostate cancer on intermittent androgen suppression, tracked by PSA. PSA reflects activity, not tumor size."
MALIGNANCY_SCOPE = "Breast masses described by fine-needle-aspirate nuclear features only. It cannot assess other cancers or other tests."
SCENARIO_NOTICE = ("Future schedules are model projections under the assumed dynamics. They were not tested as "
                   "interventions, so they are not evidence that one schedule is better.")
MIN_HISTORY_VISITS = 3
FORECAST_STEP_DAYS = 14.0


class TumorIntelligenceRegistry:
    _lock = threading.Lock()
    _thread: Optional[threading.Thread] = None
    _progress = "idle"
    _error: Optional[str] = None
    _intensity: Optional[Dict] = None
    _malignancy: Optional[Dict] = None

    @classmethod
    def _load_intensity(cls) -> Optional[Dict]:
        if cls._intensity is None and INTENSITY_ARTIFACT.is_file():
            cls._intensity = json.loads(INTENSITY_ARTIFACT.read_text(encoding="utf-8"))
        return cls._intensity

    @classmethod
    def _load_malignancy(cls) -> Optional[Dict]:
        if cls._malignancy is None and MALIGNANCY_ARTIFACT.is_file():
            loaded = joblib.load(MALIGNANCY_ARTIFACT)
            # A model saved by another sklearn version is rebuilt rather than trusted.
            if loaded.get("sklearn_version") == sklearn.__version__ and loaded.get("dataset_sha256") == WDBC.sha256:
                cls._malignancy = loaded
        return cls._malignancy

    @classmethod
    def _train_missing(cls, retrain: bool) -> None:
        def report(message: str) -> None:
            cls._progress = message

        try:
            if retrain or cls._load_malignancy() is None:
                train_malignancy(progress=report)
                cls._malignancy = None
            if retrain or cls._load_intensity() is None:
                train_intensity(progress=report)
                cls._intensity = None
            cls._progress = "idle"
        except Exception as err:
            cls._error = str(err)
            cls._progress = "failed"

    @classmethod
    def ensure_training(cls, retrain: bool = False) -> None:
        with cls._lock:
            if cls._thread is not None and cls._thread.is_alive():
                return
            cls._error = None
            cls._progress = "Starting training"
            cls._thread = threading.Thread(target=cls._train_missing, args=(retrain,), daemon=True)
            cls._thread.start()

    @classmethod
    def _is_training(cls) -> bool:
        return cls._thread is not None and cls._thread.is_alive()

    @classmethod
    def _training_response(cls) -> Dict:
        if cls._error:
            return {"status": "failed", "error": cls._error}
        return {"status": "training", "progress": cls._progress}

    @classmethod
    def status(cls, start_if_missing: bool = True) -> Dict:
        training = cls._is_training()
        intensity = None if training else cls._load_intensity()
        malignancy = None if training else cls._load_malignancy()
        ready = intensity is not None and malignancy is not None
        if not ready and not training and start_if_missing and not cls._error:
            cls.ensure_training()
            training = True
        response: Dict = {"status": "ready" if ready else ("failed" if cls._error else "training"),
                          "progress": cls._progress, "error": cls._error, "notice": RESEARCH_NOTICE}
        if intensity:
            response["intensity"] = {
                "scope": INTENSITY_SCOPE, "trainedAt": intensity["trained_at"], "nPatients": intensity["n_patients"],
                "evaluation": {k: v for k, v in intensity["evaluation"].items() if k != "per_patient"},
            }
        if malignancy:
            metrics = malignancy["artifact"].metrics
            response["malignancy"] = {"scope": MALIGNANCY_SCOPE, "trainedAt": malignancy["trained_at"],
                                      "datasetCitation": WDBC.citation, "evaluation": metrics,
                                      "heldOutExamples": malignancy["artifact"].holdout_examples}
        return response

    @classmethod
    def list_patients(cls) -> Dict:
        cohort = load_ias_cohort(ensure_ias_dataset())
        return {"status": "success", "patients": [
            {"id": f"{s.cohort}/{s.patient_id}", "cohort": s.cohort, "patientId": s.patient_id,
             "nVisits": int(s.observed.sum()), "nCycles": int(len(set(s.cycle.tolist())))}
            for s in cohort]}

    @staticmethod
    def _series_from_visits(visits: List[Dict]) -> PatientSeries:
        if not isinstance(visits, list):
            raise ValueError("visits must be a list.")
        days, psa, on = [], [], []
        for visit in visits:
            value = visit.get("psa")
            if value is not None and float(value) < 0.0:
                raise ValueError("PSA cannot be negative.")
            days.append(float(visit["day"]))
            psa.append(np.nan if value is None else float(value))
            on.append(1 if visit.get("onTreatment") else 0)
        return PatientSeries("request", "request", np.array(days), np.array(psa), np.array(on),
                             np.ones(len(days), dtype=int))

    @classmethod
    def simulate(cls, payload: Dict) -> Dict:
        artifact = None if cls._is_training() else cls._load_intensity()
        if artifact is None:
            cls.ensure_training()
            return cls._training_response()

        if payload.get("cohortPatientId"):
            matches = [s for s in load_ias_cohort(ensure_ias_dataset())
                       if f"{s.cohort}/{s.patient_id}" == payload["cohortPatientId"]]
            if not matches:
                raise ValueError(f"Unknown cohort patient: {payload['cohortPatientId']}")
            series = matches[0]
        else:
            if payload.get("indication") != artifact["indication"]:
                return {"status": "out_of_scope", "reason": INTENSITY_SCOPE}
            series = cls._series_from_visits(payload.get("visits", []))

        if int(series.observed.sum()) < MIN_HISTORY_VISITS:
            return {"status": "abstain", "reason": f"At least {MIN_HISTORY_VISITS} PSA measurements are required."}

        prior = PopulationPrior.from_dict(artifact["prior"])
        theta, _ = fit_patient(series, prior)
        last = int(np.where(series.observed)[0][-1])
        visible = series.truncated(np.arange(len(series.days)) <= last)
        fitted = rollout(theta, visible, prior.lag_days)

        schedule = payload.get("futureSchedule") or [{"days": 180, "onTreatment": bool(visible.on_treatment[-1])}]
        future_days, future_on = [], []
        t = float(visible.days[-1])
        phases = [(float(p["days"]), 1 if p.get("onTreatment") else 0) for p in schedule]
        if sum(d for d, _ in phases) > 5 * DAYS_PER_YEAR or any(d <= 0 for d, _ in phases):
            raise ValueError("futureSchedule phases must be positive and total at most 5 years.")
        for duration, state in phases:
            steps = max(1, int(np.ceil(duration / FORECAST_STEP_DAYS)))
            for _ in range(steps):
                t += duration / steps
                future_days.append(t)
                future_on.append(state)
        horizon = len(future_days)
        extended = PatientSeries(
            series.patient_id, series.cohort,
            np.concatenate([visible.days, future_days]),
            np.concatenate([visible.psa, np.full(horizon, np.nan)]),
            # A state applies to the interval that follows its visit.
            np.concatenate([visible.on_treatment[:-1], [phases[0][1]], future_on[1:], [future_on[-1]]]),
            np.concatenate([visible.cycle, np.full(horizon, visible.cycle[-1])]),
        )
        forecast = rollout(theta, extended, prior.lag_days, start=len(visible.days) - 1)[-horizon:]

        widths = artifact["interval_half_widths"]
        trajectory = []
        for day, value in zip(future_days, forecast):
            idx = horizon_bin(day - visible.days[-1])
            trajectory.append({
                "day": day, "psa": float(np.exp(value)),
                "low80": float(np.exp(value - widths["80"][idx])), "high80": float(np.exp(value + widths["80"][idx])),
                "low95": float(np.exp(value - widths["95"][idx])), "high95": float(np.exp(value + widths["95"][idx])),
            })

        cum_on = cumulative_on_days(visible)
        current_floor = floor_now(theta, cum_on)
        y_now = float(visible.log_psa[-1])
        if visible.on_treatment[-1]:
            rate = -float(np.exp(theta[1])) * (y_now - current_floor)
        else:
            rate = float(np.exp(theta[3])) * (visible.baseline_log_psa + float(theta[2]) - y_now)

        evaluation = artifact["evaluation"]
        return {
            "status": "success",
            "notice": RESEARCH_NOTICE, "scope": INTENSITY_SCOPE, "scenarioNotice": SCENARIO_NOTICE,
            "intensity": {
                "definition": "These describe this patient's PSA and are not a relapse risk score. In the validation below, the Cycle 1 nadir PSA predicted relapse better than the estimated floor did, so the earlier intensity index was retired.",
                "floorPsa": float(np.exp(current_floor)),
                "currentPsa": float(np.exp(y_now)),
                "doublingTimeDays": float(np.log(2) / rate) if rate > 1e-6 else None,
                "resistanceDriftPerYear": float(theta[4]),
                "cumulativeOnTreatmentDays": cum_on,
            },
            "history": [{"day": float(d), "psa": None if np.isnan(o) else float(o), "fitted": float(np.exp(f)),
                         "onTreatment": bool(s)}
                        for d, o, f, s in zip(visible.days, visible.psa, fitted, visible.on_treatment)],
            "forecast": trajectory,
            "validation": {"cycle2Forecast": evaluation["cycle2_forecast"],
                           "intervalCoverage": evaluation["interval_coverage"],
                           "relapseDiscrimination": evaluation["relapse_discrimination"]},
        }

    @classmethod
    def classify_mass(cls, payload: Dict) -> Dict:
        artifact = None if cls._is_training() else cls._load_malignancy()
        if artifact is None:
            cls.ensure_training()
            return cls._training_response()
        if not isinstance(payload.get("features"), dict):
            raise ValueError("features must be an object of nuclear measurements.")
        result = classify(artifact["artifact"], payload["features"])
        return {"status": "success", "notice": RESEARCH_NOTICE, "scope": MALIGNANCY_SCOPE, **result,
                "evaluation": artifact["artifact"].metrics["locked_test"]}
