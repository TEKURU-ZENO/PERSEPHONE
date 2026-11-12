"""
Imaging and pathology features for the response module. The values the record provides are reported as they are.
No composite imaging score is computed: the earlier weighted sum had no validation behind it.
"""
from backend.python.compute.response_intelligence.availability import NOT_AVAILABLE, NO_OUTCOME_MODEL

FEATURES = ("tumor_purity", "necrosis_ratio", "til_density", "heterogeneity_index")


class ImagingBiomarkerExtractor:
    """Reports the imaging and pathology values in the record."""

    @classmethod
    def extract_imaging_biomarkers(cls, vector):
        values = {name: vector.get_feature("imaging", name) for name in FEATURES}
        missing = [name for name, value in values.items() if value is None]
        return {
            "name": "Imaging Biomarker Suite",
            "value": None,
            "status": NOT_AVAILABLE if len(missing) == len(FEATURES) else "REPORTED",
            "confidence": None,
            "uncertainty": None,
            "metrics": values,
            "missing_inputs": missing,
            "evidence_basis": [f"{name}: {value:g}" for name, value in values.items() if value is not None],
            "reason": "Provided values only. " + NO_OUTCOME_MODEL,
            "model_version": "imaging-report-v2",
            "calibration_status": "not a model",
        }
