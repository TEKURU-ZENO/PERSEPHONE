"""
Resistance mechanisms.

Not inferred here. The earlier version "detected" a BRCA reversion mutation from a ctDNA level of 3% or more, an
EGFR gatekeeper mutation from 2% or more, and PI3K bypass signalling from tumour growth and necrosis. None of those
follows from the inputs: a mechanism has to be found in sequencing, not guessed from how much ctDNA there is.

Resistance is checked where it can be: the evidence pipeline looks up curated resistance evidence (CIViC and
MOAlmanac) for the patient's own alterations and the proposed drug, and blocks a drug when that evidence is against it.
"""
from backend.python.compute.response_intelligence.availability import not_available

REASON = ("Resistance mechanisms are not inferred from ctDNA levels or growth rates. The evidence pipeline checks the "
          "patient's recorded alterations against curated resistance evidence for the proposed drug.")


class ResistanceMechanismDetector:
    @classmethod
    def detect_mechanisms(cls, vector):
        return not_available(
            "Resistance Mechanism Analysis",
            reason=REASON,
            state="Not assessed here",
            has_active_resistance=None,
            detected_mechanisms_count=0,
            mechanisms=[],
            model_version="resistance-detector-v2",
        )
