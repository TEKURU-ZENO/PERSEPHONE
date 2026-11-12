"""
Response concordance between imaging and ctDNA.

Not classified. The earlier version called a patient "Concordant Response" or "Molecular-Only Progression" from
two invented thresholds (0.05 cm3 a day, 2% VAF) on single values, with fixed "concordance scores". A response call
needs measurements over time against a baseline (RECIST 1.1 for imaging), which the monitoring module does from the
timeline. Here the values the record provides are shown as they are.
"""
from backend.python.compute.response_intelligence.availability import not_available


class MultimodalResponseClassifier:
    @classmethod
    def classify_response(cls, vector):
        observed = {
            "volume_velocity": vector.get_feature("longitudinal", "volume_velocity"),
            "ctdna_vaf_pct": vector.get_feature("longitudinal", "ctdna_vaf_pct"),
            "til_density": vector.get_feature("imaging", "til_density"),
        }
        result = not_available(
            "Multimodal Response Concordance",
            reason="A response call needs serial measurements against a baseline (RECIST 1.1 for imaging); "
                   "see the monitoring timeline. No concordance score is estimated.",
            category=None,
            concordance_score=None,
            description=None,
            features=observed,
            model_version="response-classifier-v2",
        )
        result["evidence_basis"] = [f"{name}: {value:g}" for name, value in observed.items() if value is not None]
        return result
