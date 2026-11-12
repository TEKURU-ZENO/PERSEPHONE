"""
Resistance risk, time to acquired resistance and escape pathways.

Not estimated. The earlier risk started at 0.25 and added fixed amounts per signal, its time to resistance was a
straight-line function of that risk, and it listed the same three escape pathways (ATR, PI3K, antibody-drug
conjugates) for every patient whatever the cancer or drug. None of it was derived from outcomes or from the
patient's own findings.
"""
from backend.python.compute.response_intelligence.availability import not_available
from backend.python.compute.response_intelligence.resistance.detector import REASON, ResistanceMechanismDetector


class ResistanceEscapePredictor:
    @classmethod
    def predict_escape(cls, vector):
        missing = ()
        return {
            "name": "Resistance & Escape Prediction",
            "status": "NOT_AVAILABLE",
            "reason": REASON,
            "underlying_mechanisms": ResistanceMechanismDetector.detect_mechanisms(vector)["mechanisms"],
            "resistance_risk": not_available("Resistance risk", missing=missing, model_version="resistance-v2"),
            "time_to_acquired_resistance_days": not_available("Time to acquired resistance (days)", missing=missing, model_version="resistance-v2"),
            "predicted_escape_pathways": [],
        }
