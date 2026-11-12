"""
Composite Actionability Score. Not computed: the earlier score was a hand-weighted sum (genomic 40%, imaging 25%,
digital 20%, pharmacologic 15%) mapped to tiers such as "Highly Favorable", with nothing tying it to outcomes.
The genomic statuses, which rest on established cut-offs, are passed through instead.
"""
from backend.python.compute.response_intelligence.availability import not_available
from backend.python.compute.response_intelligence.biomarkers.genomic import GenomicBiomarkerExtractor


class CompositeBiomarkerSynthesizer:
    @classmethod
    def synthesize_composite(cls, vector):
        genomic = GenomicBiomarkerExtractor.extract_genomic_biomarkers(vector)
        return not_available(
            "Composite Actionability Score",
            code="CAS",
            response_likelihood_tier=None,
            genomic_statuses={k: genomic["metrics"][k] for k in ("hrd_status", "tmb_status", "msi_status")},
            model_version="composite-bm-v2",
        )
