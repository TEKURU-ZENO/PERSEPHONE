"""
Treatment response prediction: response rate, disease control, progression-free survival and depth of response.

Not computed. The earlier version started from fixed rates (0.75 for any PARP inhibitor with HRD, whatever the
cancer), adjusted them by hand-set weights, and reported a "95% interval" of plus or minus a constant and a
"confidence" that only counted how many inputs were filled in. None of it came from patient outcomes, so each
result is now reported as not available, with the reason.
"""
from backend.python.compute.response_intelligence.availability import not_available


class TreatmentResponsePredictor:
    @classmethod
    def predict_response(cls, vector, proposed_drug=None):
        drug = (proposed_drug or "").strip() or vector.get_feature("pharmacologic", "candidate_drug")
        # No inputs are listed as missing: supplying them would not produce a prediction, since there is no model.
        missing = ()
        return {
            "drug_evaluated": drug,
            "status": "NOT_AVAILABLE",
            "predicted_orr": not_available("Objective response rate", missing=missing, model_version="response-v2"),
            "predicted_dcr": not_available("Disease control rate", missing=missing, model_version="response-v2"),
            "predicted_pfs_days": not_available("Progression-free survival (days)", missing=missing, model_version="response-v2"),
            "predicted_depth_of_response": not_available("Depth of response (%)", missing=missing, model_version="response-v2"),
        }
