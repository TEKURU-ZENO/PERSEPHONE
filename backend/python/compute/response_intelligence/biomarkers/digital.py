"""
Digital Biomarker Index. Not computed: the earlier index was a hand-weighted sum of imaging values with no
validation against outcomes, so it is reported as not available.
"""
from backend.python.compute.response_intelligence.availability import not_available


class DigitalBiomarkerEngine:
    @classmethod
    def compute_digital_biomarker(cls, vector):
        return not_available("Digital Biomarker Index", code="DBI", model_version="digital-bm-v2")
