"""
backend/python/compute/clinical_evidence/patient_input.py

Reads required patient fields. A missing field is an error, because a default such as ovarian cancer
with BRCA1 would produce a confident recommendation for a patient who does not have that disease.
"""

from typing import Any, Dict, List


def _variant_text(variant: Any) -> str:
    if isinstance(variant, dict):
        return " ".join(str(variant[key]) for key in ("gene", "variant") if variant.get(key))
    return str(variant)


def raw_patient_variants(patient: Dict[str, Any]) -> Any:
    """API callers send variants at the top level. Dashboard patients keep them under genomics."""
    for variants in (patient.get("variants"), patient.get("somatic_mutations"), (patient.get("genomics") or {}).get("variants")):
        if variants is not None:
            return variants
    return None


def required_patient_fields(patient: Any) -> Dict[str, Any]:
    """Returns cancer type, stage and variant names. An empty variant list means none were found."""
    patient = patient if isinstance(patient, dict) else {}
    cancer_type = patient.get("cancer_type") or patient.get("diagnosis") or patient.get("cancerType")
    stage = patient.get("stage")
    variants = raw_patient_variants(patient)

    missing: List[str] = []
    if not cancer_type:
        missing.append("cancer type (cancer_type, diagnosis or cancerType)")
    if not stage:
        missing.append("stage")
    if not isinstance(variants, list):
        missing.append("variants (a list, empty if none were found)")
    if missing:
        raise ValueError(f"Patient is missing required fields: {', '.join(missing)}.")
    return {"cancer_type": str(cancer_type), "stage": str(stage), "somatic_mutations": [_variant_text(v) for v in variants]}
