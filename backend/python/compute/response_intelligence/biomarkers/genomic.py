"""
Genomic biomarkers for the response module: HRD, TMB and MSI status, each read only from what the record provides
and judged against an established cut-off. A status the record cannot settle is "not assessed".

Cut-offs:
- HRD: a genomic instability score of 42 or more (the Myriad myChoice cut-off used in the olaparib and niraparib
  approvals), or a BRCA1/BRCA2 variant the record calls pathogenic or deleterious. A BRCA variant listed without
  a classification, or called a VUS or benign, does not count either way.
- TMB-high: 10 or more mutations per megabase (the cut-off in pembrolizumab's tumour-agnostic approval).
- MSI-high: as reported; nothing is inferred from other findings.
No combined "synthetic lethality" or response score is computed: none has been validated.
"""
import re

from backend.python.compute.response_intelligence.availability import NOT_AVAILABLE

HRD_SCORE_CUTOFF = 42.0
TMB_HIGH_CUTOFF = 10.0
PATHOGENIC = re.compile(r"\b(likely\s+)?pathogenic\b|\bdeleterious\b|\bloss[- ]of[- ]function\b|\bframeshift\b|\bnonsense\b|\btruncating\b", re.I)
NOT_PATHOGENIC = re.compile(r"\bvus\b|uncertain|\b(likely\s+)?benign\b|wild[- ]?type|\bnegative\b|\bno\s+(?:\w+\s+){0,3}(mutation|variant|alteration)", re.I)
BRCA = re.compile(r"(?<![A-Za-z0-9])BRCA[12](?![A-Za-z0-9])", re.I)


def brca_findings(variants):
    """Each listed BRCA1/2 variant, with whether the record calls it pathogenic."""
    found = []
    for text in variants or []:
        text = str(text)
        if not BRCA.search(text):
            continue
        if NOT_PATHOGENIC.search(text):
            call = "not pathogenic or uncertain"
        elif PATHOGENIC.search(text):
            call = "pathogenic"
        else:
            call = "classification not stated"
        found.append({"variant": text, "classification": call})
    return found


class GenomicBiomarkerExtractor:
    """Reports HRD, TMB and MSI status from the record."""

    @classmethod
    def extract_genomic_biomarkers(cls, vector):
        variants = vector.get_feature("genomic", "variants") or []
        hrd_score = vector.get_feature("genomic", "hrd_score")
        tmb = vector.get_feature("genomic", "tmb_mut_per_mb")
        msi = vector.get_feature("genomic", "msi_status")
        brca = brca_findings(variants)

        basis, missing = [], []
        if any(b["classification"] == "pathogenic" for b in brca):
            hrd_status = "positive"
            basis.append("Pathogenic BRCA1/2 variant in the record: " + ", ".join(b["variant"] for b in brca if b["classification"] == "pathogenic"))
        elif hrd_score is not None:
            hrd_status = "positive" if hrd_score >= HRD_SCORE_CUTOFF else "negative"
            basis.append(f"HRD score {hrd_score:g} against a cut-off of {HRD_SCORE_CUTOFF:g}")
        else:
            hrd_status = "not assessed"
            missing.append("hrd_score")
        for b in brca:
            if b["classification"] != "pathogenic":
                basis.append(f"{b['variant']}: {b['classification']}, so it does not decide HRD status")

        if tmb is None:
            tmb_status = "not assessed"
            missing.append("tmb_mut_per_mb")
        else:
            tmb_status = "high" if tmb >= TMB_HIGH_CUTOFF else "not high"
            basis.append(f"TMB {tmb:g} mut/Mb against a cut-off of {TMB_HIGH_CUTOFF:g}")

        if msi is None:
            msi_status = "not assessed"
            missing.append("msi_status")
        else:
            msi_status = "MSI-H" if str(msi).upper().replace(" ", "") in ("MSI-H", "MSIH", "MSI-HIGH", "DMMR") else str(msi)
            basis.append(f"MSI status as reported: {msi}")

        return {
            "name": "Genomic Biomarker Suite",
            # There is no single genomic score; the statuses below are the result.
            "value": None,
            "status": "REPORTED" if len(missing) < 3 else NOT_AVAILABLE,
            "confidence": None,
            "uncertainty": None,
            "metrics": {
                "hrd_score": hrd_score,
                "hrd_status": hrd_status,
                "is_hrd_positive": True if hrd_status == "positive" else (False if hrd_status == "negative" else None),
                "brca_findings": brca,
                "tmb_mut_per_mb": tmb,
                "tmb_status": tmb_status,
                "is_tmb_high": True if tmb_status == "high" else (False if tmb_status == "not high" else None),
                "msi_status": msi_status,
                "is_msi_high": True if msi_status == "MSI-H" else (None if msi is None else False),
            },
            "missing_inputs": missing,
            "evidence_basis": basis,
            "model_version": "genomic-status-v2",
            "calibration_status": "established cut-offs; not a response model",
        }
