"""
Case Contract Schema v1.0 for PERSEPHONE OS.
Defines canonical input structures, case context identifiers, and execution run metadata.
"""
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
import time
import uuid


@dataclass
class ExecutionRunMetadata:
    """Tracks identity and idempotency for a specific execution invocation."""
    case_id: str
    run_id: str = field(default_factory=lambda: f"RUN-{int(time.time()*1000)}-{uuid.uuid4().hex[:6]}")
    idempotency_key: str = field(default_factory=lambda: uuid.uuid4().hex)
    manifest_id: Optional[str] = None
    created_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "run_id": self.run_id,
            "idempotency_key": self.idempotency_key,
            "manifest_id": self.manifest_id,
            "created_at": self.created_at
        }


class CaseSchemaValidator:
    """Validates raw patient case inputs against Case Contract v1.0."""
    REQUIRED_PATIENT_FIELDS = ["id"]

    @classmethod
    def validate_patient_case(cls, patient: Dict[str, Any]) -> Dict[str, Any]:
        required = ["id", "name", "cancer_type", "variants", "labs"]
        missing = [f for f in required if f not in patient]
        return {
            "valid": len(missing) == 0,
            "missing_fields": missing,
            "patient_id": patient.get("id")
        }

    @classmethod
    def validate_case_input(cls, payload: Dict[str, Any]) -> Dict[str, Any]:
        patient = payload.get("patient") or payload.get("patient_data") or {}
        if not patient and payload.get("patientId"):
            patient = {"id": payload["patientId"]}

        for req in cls.REQUIRED_PATIENT_FIELDS:
            if patient.get(req) in (None, ""):
                raise ValueError(f"Case Contract v1.0 violation: Missing required patient field '{req}'")

        def number(field):
            value = patient.get(field)
            return float(value) if value is not None else None

        # Normalize patient structure. Anything not supplied stays None or empty.
        normalized_patient = {
            "id": str(patient.get("id")),
            "name": patient.get("name"),
            "age": int(patient["age"]) if patient.get("age") is not None else None,
            "cancer_type": patient.get("cancer_type", patient.get("diagnosis")),
            "stage": patient.get("stage"),
            "variants": list(patient.get("variants") or []),
            "hrd_score": number("hrd_score"),
            "tmb_score": number("tmb_score"),
            "carrying_capacity": number("carrying_capacity"),
            "resistant_fraction": number("resistant_fraction"),
            "labs": dict(patient.get("labs") or {})
        }

        imaging = payload.get("imaging") or payload.get("imaging_signals") or {}
        monitoring = payload.get("monitoring") or payload.get("monitoring_signals") or {}
        drug = payload.get("drug") or payload.get("proposed_drug")

        return {
            "patient": normalized_patient,
            "drug": drug,
            "imaging": imaging,
            "monitoring": monitoring,
            "options": payload.get("options", {})
        }
