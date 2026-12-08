"""
Mandatory Record-Origin & Provenance Contract for PERSEPHONE Scientific Data Plane.

Enforces the Real-World Evidence Only policy across clinical cohorts, experimental
models, molecular references, imaging/pathology collections, and clinician-entered cases.
Synthetic patient profiles, demo fixtures, and unverified records without provenance
are rejected before entering scientific computation or benchmark evaluation.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


class PopulationCategory(str, Enum):
    HUMAN_CLINICAL_COHORT = "HUMAN_CLINICAL_COHORT"
    EXPERIMENTAL_CANCER_MODEL = "EXPERIMENTAL_CANCER_MODEL"
    MOLECULAR_GENOMIC_REFERENCE = "MOLECULAR_GENOMIC_REFERENCE"
    RADIOLOGY_PATHOLOGY_COLLECTION = "RADIOLOGY_PATHOLOGY_COLLECTION"


class RecordOrigin(str, Enum):
    HUMAN_CLINICAL_COHORT = "HUMAN_CLINICAL_COHORT"
    CLINICAL_TRIAL = "CLINICAL_TRIAL"
    EXPERIMENTAL_ASSAY = "EXPERIMENTAL_ASSAY"
    VERIFIED_REFERENCE = "VERIFIED_REFERENCE"
    CLINICIAN_ENTERED_CASE = "CLINICIAN_ENTERED_CASE"


class EpistemicClass(str, Enum):
    OBSERVED_CLINICAL_MEASUREMENT = "OBSERVED_CLINICAL_MEASUREMENT"
    EXPERIMENTAL_MEASUREMENT = "EXPERIMENTAL_MEASUREMENT"
    VERIFIED_REFERENCE_FACT = "VERIFIED_REFERENCE_FACT"
    MODEL_DERIVED_ESTIMATE = "MODEL_DERIVED_ESTIMATE"
    SANDBOX_SIMULATION_HYPOTHESIS = "SANDBOX_SIMULATION_HYPOTHESIS"


class MissingnessStatus(str, Enum):
    COMPLETE = "COMPLETE"
    PARTIAL_WITH_EXPLICIT_MISSING = "PARTIAL_WITH_EXPLICIT_MISSING"
    MISSING = "MISSING"
    NOT_MEASURED = "NOT_MEASURED"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID = "INVALID"


class ValidationStatus(str, Enum):
    SOURCE_VERIFIED = "SOURCE_VERIFIED"
    SCHEMA_VALIDATED = "SCHEMA_VALIDATED"
    QUALITY_CONTROLLED = "QUALITY_CONTROLLED"
    CLINICIAN_ENTERED_UNVERIFIED = "CLINICIAN_ENTERED_UNVERIFIED"


class ProvenanceViolationError(ValueError):
    """Raised when synthetic, unverified, or provenance-incomplete data enters the scientific pipeline."""


PROHIBITED_SYNTHETIC_MARKERS = (
    re.compile(r"\bsynthetic[_\-\s]*(patient|cohort|clinical|outcome|twin)\b", re.IGNORECASE),
    re.compile(r"\b(elena\s+rostova|marcus\s+vance|sarah\s+chen|demo[_\-\s]*patient)\b", re.IGNORECASE),
    re.compile(r"^(patient-a|patient-b|patient-c|demo-\d+|mock-\d+|fake-\d+)$", re.IGNORECASE),
    re.compile(r"\b(VCV000000000|INVEST-G12D-01)\b"),
    re.compile(r"\bfictional\s+test\s+data\b", re.IGNORECASE),
)

MANDATORY_PROVENANCE_FIELDS = (
    "record_origin",
    "source_dataset",
    "source_record_id",
    "source_version",
    "source_file_hash",
    "license_and_access",
    "measurement_method",
    "collection_time",
    "processing_history",
    "missingness_status",
    "validation_status",
)


def compute_sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_canonical_json_sha256(data: Any) -> str:
    encoded = json.dumps(data, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class RecordOriginContract:
    record_origin: str
    source_dataset: str
    source_record_id: str
    source_version: str
    source_file_hash: str
    license_and_access: str
    measurement_method: str
    collection_time: str
    processing_history: List[str] = field(default_factory=list)
    missingness_status: str = MissingnessStatus.PARTIAL_WITH_EXPLICIT_MISSING.value
    validation_status: str = ValidationStatus.SOURCE_VERIFIED.value
    population_category: Optional[str] = None
    epistemic_class: Optional[str] = None

    def validate(self) -> "RecordOriginContract":
        if self.record_origin not in {e.value for e in RecordOrigin}:
            raise ProvenanceViolationError(
                f"Invalid record_origin '{self.record_origin}'. Must be one of {[e.value for e in RecordOrigin]}."
            )
        if not self.source_dataset or not str(self.source_dataset).strip():
            raise ProvenanceViolationError("Provenance requires a non-empty source_dataset.")
        if not self.source_record_id or not str(self.source_record_id).strip():
            raise ProvenanceViolationError("Provenance requires a non-empty source_record_id.")
        if not self.source_version or not str(self.source_version).strip():
            raise ProvenanceViolationError("Provenance requires a non-empty source_version.")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(self.source_file_hash or "")):
            raise ProvenanceViolationError(
                f"Invalid source_file_hash '{self.source_file_hash}': must be a 64-char SHA-256 hex digest."
            )
        if not self.license_and_access or not str(self.license_and_access).strip():
            raise ProvenanceViolationError("Provenance requires non-empty license_and_access.")
        if not self.measurement_method or not str(self.measurement_method).strip():
            raise ProvenanceViolationError("Provenance requires non-empty measurement_method.")
        if not self.collection_time or not str(self.collection_time).strip():
            raise ProvenanceViolationError("Provenance requires non-empty collection_time (or 'NOT_RECORDED_IN_SOURCE').")
        if not isinstance(self.processing_history, list) or len(self.processing_history) == 0:
            raise ProvenanceViolationError("Provenance requires a non-empty processing_history list.")
        if self.missingness_status not in {e.value for e in MissingnessStatus}:
            raise ProvenanceViolationError(f"Invalid missingness_status '{self.missingness_status}'.")
        if self.validation_status not in {e.value for e in ValidationStatus}:
            raise ProvenanceViolationError(f"Invalid validation_status '{self.validation_status}'.")
        if self.population_category is not None and self.population_category not in {e.value for e in PopulationCategory}:
            raise ProvenanceViolationError(f"Invalid population_category '{self.population_category}'.")

        combined_text = f"{self.source_dataset} {self.source_record_id} {' '.join(self.processing_history)}"
        for pattern in PROHIBITED_SYNTHETIC_MARKERS:
            if pattern.search(combined_text):
                raise ProvenanceViolationError(
                    f"Synthetic or prohibited demo record rejected by Real-World Evidence policy: '{combined_text}'"
                )
        return self

    def to_dict(self) -> Dict[str, Any]:
        self.validate()
        out = asdict(self)
        return {k: v for k, v in out.items() if v is not None}

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "RecordOriginContract":
        if not isinstance(raw, dict):
            raise ProvenanceViolationError("Record provenance must be a dictionary.")
        missing = [f for f in MANDATORY_PROVENANCE_FIELDS if f not in raw]
        if missing:
            raise ProvenanceViolationError(f"Record provenance missing mandatory fields: {missing}")
        contract = cls(
            record_origin=str(raw["record_origin"]),
            source_dataset=str(raw["source_dataset"]),
            source_record_id=str(raw["source_record_id"]),
            source_version=str(raw["source_version"]),
            source_file_hash=str(raw["source_file_hash"]),
            license_and_access=str(raw["license_and_access"]),
            measurement_method=str(raw["measurement_method"]),
            collection_time=str(raw["collection_time"]),
            processing_history=list(raw["processing_history"]),
            missingness_status=str(raw["missingness_status"]),
            validation_status=str(raw["validation_status"]),
            population_category=raw.get("population_category"),
            epistemic_class=raw.get("epistemic_class"),
        )
        return contract.validate()


def inspect_for_synthetic_contamination(
    record: Dict[str, Any],
    *,
    strict_scientific_mode: bool = False,
) -> Dict[str, Any]:
    """
    Audits an incoming patient or experimental case payload for synthetic/demo markers
    and constructs or validates its RecordOriginContract.

    In strict_scientific_mode=True, any synthetic marker or missing RecordOriginContract
    raises ProvenanceViolationError immediately.
    In workstation/case mode (strict_scientific_mode=False), synthetic markers in
    strictly scientific claims are flagged, and clinician-entered cases without an
    external cohort provenance block receive an explicit CLINICIAN_ENTERED_CASE contract
    with validation_status='CLINICIAN_ENTERED_UNVERIFIED'.
    """
    if not isinstance(record, dict):
        raise ProvenanceViolationError("Case payload must be a JSON object.")

    case_id = str(record.get("id") or record.get("patient_id") or record.get("case_id") or "").strip()
    name = str(record.get("name") or "").strip()
    note = str(record.get("_note") or record.get("source_note") or "").strip()

    matched_markers: List[str] = []
    for text in (case_id, name, note, str(record.get("record_origin") or "")):
        if not text:
            continue
        for pat in PROHIBITED_SYNTHETIC_MARKERS:
            m = pat.search(text)
            if m:
                matched_markers.append(m.group(0))

    if record.get("is_synthetic") is True or str(record.get("origin_type", "")).lower() == "synthetic":
        matched_markers.append("is_synthetic=True")

    if strict_scientific_mode and matched_markers:
        raise ProvenanceViolationError(
            f"Prohibited synthetic/demo record blocked from scientific pipeline (markers={matched_markers})."
        )

    existing_prov = record.get("provenance")
    if isinstance(existing_prov, dict) and all(k in existing_prov for k in MANDATORY_PROVENANCE_FIELDS):
        contract = RecordOriginContract.from_dict(existing_prov)
        return {
            "valid_for_scientific_pipeline": len(matched_markers) == 0,
            "is_legacy_or_synthetic_fixture": len(matched_markers) > 0,
            "synthetic_markers": matched_markers,
            "contract": contract.to_dict(),
        }

    if strict_scientific_mode:
        raise ProvenanceViolationError(
            f"Record '{case_id or '<unnamed>'}' lacks a mandatory 11-field RecordOriginContract."
        )

    # Compute missingness explicitly across core clinical domains
    core_domains = ("diagnosis", "cancer_type", "stage", "variants", "labs", "timeline", "imaging", "pathology")
    present = [
        k for k in core_domains
        if record.get(k) not in (None, "", [], {})
    ]
    missing_status = (
        MissingnessStatus.COMPLETE.value
        if len(present) >= 6
        else (MissingnessStatus.PARTIAL_WITH_EXPLICIT_MISSING.value if present else MissingnessStatus.MISSING.value)
    )

    payload_hash = compute_canonical_json_sha256(
        {k: v for k, v in record.items() if k not in ("provenance", "telemetry")}
    )
    contract = RecordOriginContract(
        record_origin=RecordOrigin.CLINICIAN_ENTERED_CASE.value,
        source_dataset=str(record.get("source_dataset") or "WORKSTATION_DIRECT_ENTRY"),
        source_record_id=case_id if case_id and not matched_markers else f"CASE-{payload_hash[:12]}",
        source_version=str(record.get("source_version") or "v2.0"),
        source_file_hash=payload_hash,
        license_and_access="Research / Local Authorized Session Only",
        measurement_method=str(record.get("measurement_method") or "Structured clinical entry"),
        collection_time=str(record.get("collection_time") or record.get("created_at") or "NOT_RECORDED_IN_SOURCE"),
        processing_history=["schema_validation", "explicit_missingness_tagging"],
        missingness_status=missing_status,
        validation_status=ValidationStatus.CLINICIAN_ENTERED_UNVERIFIED.value,
        population_category=PopulationCategory.HUMAN_CLINICAL_COHORT.value,
        epistemic_class=EpistemicClass.OBSERVED_CLINICAL_MEASUREMENT.value,
    )

    return {
        "valid_for_scientific_pipeline": False,
        "valid_for_exploratory_workstation": len(matched_markers) == 0,
        "is_legacy_or_synthetic_fixture": len(matched_markers) > 0,
        "synthetic_markers": matched_markers,
        "contract": contract.to_dict(),
    }


def summarize_explicit_missingness(patient: Dict[str, Any], required_labs: Sequence[str] = ("eGFR", "AST_ALT_xULN", "ANC", "platelets", "QTc")) -> Dict[str, str]:
    """
    Produces an explicit domain-by-domain missingness map for a clinical record.
    Never substitutes defaults for missing values.
    """
    labs = patient.get("labs") or patient.get("organ_function") or patient.get("organFunction") or {}
    variants = patient.get("variants") or (patient.get("genomics") or {}).get("variants") or patient.get("somatic_mutations")
    timeline = patient.get("timeline") or patient.get("visits")
    imaging = patient.get("imaging") or patient.get("dicom_studies")
    pathology = patient.get("pathology") or patient.get("wsi_slides")
    prior_tx = patient.get("prior_therapies") or patient.get("priorTherapies")

    status_map: Dict[str, str] = {
        "diagnosis": MissingnessStatus.COMPLETE.value if (patient.get("cancer_type") or patient.get("diagnosis")) else MissingnessStatus.MISSING.value,
        "stage": MissingnessStatus.COMPLETE.value if patient.get("stage") else MissingnessStatus.MISSING.value,
        "somatic_genomics": MissingnessStatus.COMPLETE.value if variants else MissingnessStatus.NOT_MEASURED.value,
        "longitudinal_timeline": MissingnessStatus.COMPLETE.value if timeline else MissingnessStatus.NOT_MEASURED.value,
        "radiology_imaging": MissingnessStatus.COMPLETE.value if imaging else MissingnessStatus.NOT_MEASURED.value,
        "digital_pathology": MissingnessStatus.COMPLETE.value if pathology else MissingnessStatus.NOT_MEASURED.value,
        "treatment_history": MissingnessStatus.COMPLETE.value if prior_tx else MissingnessStatus.NOT_MEASURED.value,
        "hrd_score": MissingnessStatus.COMPLETE.value if patient.get("hrd_score") is not None else MissingnessStatus.NOT_MEASURED.value,
        "tmb": MissingnessStatus.COMPLETE.value if (patient.get("tmb") is not None or (patient.get("genomics") or {}).get("tumorMutationalBurden") is not None) else MissingnessStatus.NOT_MEASURED.value,
    }
    for lab in required_labs:
        status_map[f"lab.{lab}"] = MissingnessStatus.COMPLETE.value if labs.get(lab) is not None else MissingnessStatus.NOT_MEASURED.value
    return status_map
