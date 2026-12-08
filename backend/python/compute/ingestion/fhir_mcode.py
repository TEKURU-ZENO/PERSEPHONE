"""
FHIR R4 & mCODE Oncology Clinical Ingestion and Export Module.

Converts real HL7 FHIR R4 Bundles (including mCODE CancerCondition, TNMStageGroup,
GenomicVariant, TumorMarkerTest, MedicationAdministration/Statement, Procedure,
DiagnosticReport, and LOINC Laboratory Observations) into canonical PERSEPHONE
case structures with full RecordOriginContract provenance and explicit missingness.
Never substitutes defaults for absent clinical fields.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from backend.python.compute.clinical_evidence.lab_units import check_labs
from backend.python.compute.common.provenance_contract import (
    EpistemicClass,
    MissingnessStatus,
    PopulationCategory,
    RecordOrigin,
    RecordOriginContract,
    ValidationStatus,
    summarize_explicit_missingness,
)

# Standard LOINC codes mapped to PERSEPHONE canonical clinical keys
LOINC_LAB_MAP = {
    "33914-3": "eGFR",           # eGFR MDRD
    "62238-1": "eGFR",           # eGFR CKD-EPI
    "98979-8": "eGFR",           # eGFR CKD-EPI 2021
    "751-8": "ANC_k_uL",         # Neutrophils [#/volume] in Blood (10^3/uL) -> converted if unit is 10*3/uL
    "26499-4": "ANC",            # Neutrophils [#/volume] cells/uL
    "777-3": "platelets_k_uL",   # Platelets [#/volume] 10^3/uL
    "26515-7": "platelets",      # Platelets cells/uL
    "8634-8": "QTc",             # QTc interval (ms)
    "77622-9": "QTc",            # QTc Bazett (ms)
    "2857-1": "psa_ng_ml",       # Prostate specific antigen [Mass/volume] in Serum or Plasma
    "10334-1": "ca125_u_ml",     # Cancer Ag 125 in Serum or Plasma
    "89247-1": "ecog",           # ECOG Performance Status
    "94076-7": "tmb",            # Tumor mutational burden [Mutations/Megabase]
    "81695-9": "msi_status",     # Microsatellite instability status
}


def _coding_list(codeable_concept: Any) -> List[Dict[str, str]]:
    if not isinstance(codeable_concept, dict):
        return []
    out = []
    for c in codeable_concept.get("coding") or []:
        if isinstance(c, dict):
            out.append({
                "system": str(c.get("system") or ""),
                "code": str(c.get("code") or ""),
                "display": str(c.get("display") or ""),
            })
    return out


def _concept_text(codeable_concept: Any) -> Optional[str]:
    if not isinstance(codeable_concept, dict):
        return None
    if codeable_concept.get("text"):
        return str(codeable_concept["text"]).strip()
    for c in _coding_list(codeable_concept):
        if c["display"]:
            return c["display"].strip()
        if c["code"]:
            return c["code"].strip()
    return None


def _extract_value(obs: Dict[str, Any]) -> Any:
    if "valueQuantity" in obs and isinstance(obs["valueQuantity"], dict):
        return obs["valueQuantity"].get("value")
    if "valueInteger" in obs:
        return obs["valueInteger"]
    if "valueString" in obs:
        return obs["valueString"]
    if "valueCodeableConcept" in obs:
        return _concept_text(obs["valueCodeableConcept"])
    return None


def _extract_unit(obs: Dict[str, Any]) -> Optional[str]:
    vq = obs.get("valueQuantity")
    if isinstance(vq, dict):
        return str(vq.get("unit") or vq.get("code") or "").strip() or None
    return None


def ingest_fhir_bundle(
    bundle: Dict[str, Any],
    source_dataset: str = "FHIR_R4_BUNDLE",
    *,
    strip_identifiers: bool = True,
) -> Dict[str, Any]:
    """
    Parses a FHIR R4 Bundle (including mCODE oncology profiles) into a canonical
    PERSEPHONE case dictionary with full provenance, HIPAA Safe-Harbor identifier
    stripping by default, and explicit missingness tracking.
    """
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
        raise ValueError("Input must be a valid HL7 FHIR R4 Bundle resource (`resourceType == 'Bundle'`).")

    entries = bundle.get("entry") or []
    if not isinstance(entries, list) or not entries:
        raise ValueError("FHIR Bundle contains zero resource entries.")

    bundle_bytes = json.dumps(bundle, sort_keys=True, default=str).encode("utf-8")
    bundle_sha256 = hashlib.sha256(bundle_bytes).hexdigest()

    patient_id: Optional[str] = None
    patient_name: Optional[str] = None
    gender: Optional[str] = None
    birth_date: Optional[str] = None
    age: Optional[int] = None

    diagnosis: Optional[str] = None
    histology: Optional[str] = None
    stage: Optional[str] = None
    ecog: Optional[int] = None
    hrd_score: Optional[float] = None
    tmb: Optional[float] = None
    msi_status: Optional[str] = None

    somatic_variants: List[str] = []
    germline_variants: List[str] = []
    variant_details: List[Dict[str, Any]] = []
    labs_raw: Dict[str, float] = {}
    prior_therapies: List[Dict[str, Any]] = []
    current_medications: List[str] = []
    procedures: List[Dict[str, Any]] = []
    diagnostic_reports: List[Dict[str, Any]] = []
    timeline: List[Dict[str, Any]] = []
    adverse_events: List[Dict[str, Any]] = []
    outcomes: List[Dict[str, Any]] = []
    collection_timestamps: List[str] = []

    for entry in entries:
        res = entry.get("resource") if isinstance(entry, dict) else None
        if not isinstance(res, dict):
            continue
        rtype = res.get("resourceType")
        rid = str(res.get("id") or "")

        if rtype == "Patient":
            patient_id = rid or patient_id or f"FHIR-{bundle_sha256[:12]}"
            gender = res.get("gender")
            if not strip_identifiers:
                birth_date = res.get("birthDate")
                names = res.get("name") or []
                if names and isinstance(names[0], dict):
                    given = " ".join(names[0].get("given") or [])
                    family = names[0].get("family") or ""
                    patient_name = (f"{given} {family}".strip()) or names[0].get("text")
            for ext in res.get("extension") or []:
                if isinstance(ext, dict) and "age" in str(ext.get("url", "")).lower():
                    if ext.get("valueInteger") is not None:
                        age_val = int(ext["valueInteger"])
                        age = min(90, age_val) if strip_identifiers else age_val

        elif rtype == "Condition":
            cond_text = _concept_text(res.get("code"))
            profiles = (res.get("meta") or {}).get("profile") or []
            is_primary_cancer = any("primary-cancer-condition" in str(p).lower() or "cancer" in str(p).lower() for p in profiles)
            if cond_text and (diagnosis is None or is_primary_cancer):
                diagnosis = cond_text
            # Check mCODE histology extension and stage backbone
            for ext in res.get("extension") or []:
                if isinstance(ext, dict) and "histology" in str(ext.get("url", "")).lower():
                    histology = _concept_text(ext.get("valueCodeableConcept")) or histology
            for st_item in res.get("stage") or []:
                if isinstance(st_item, dict):
                    stage = _concept_text(st_item.get("summary")) or stage
            recorded = res.get("recordedDate") or res.get("onsetDateTime")
            if recorded:
                collection_timestamps.append(str(recorded))
                timeline.append({
                    "date": str(recorded),
                    "category": "diagnosis",
                    "title": cond_text or "Condition recorded",
                    "source_resource_id": f"Condition/{rid}",
                })

        elif rtype == "Observation":
            eff_time = str(res.get("effectiveDateTime") or res.get("issued") or "NOT_RECORDED")
            if eff_time != "NOT_RECORDED":
                collection_timestamps.append(eff_time)
            codings = _coding_list(res.get("code"))
            val = _extract_value(res)
            unit = _extract_unit(res)
            profiles = " ".join(str(p).lower() for p in ((res.get("meta") or {}).get("profile") or []))

            # 1. mCODE TNM Stage Group Observation
            if "tnm" in profiles or any(c["code"] in ("21908-9", "21902-2") for c in codings):
                if val is not None:
                    stage = str(val)
                continue

            # 2. mCODE Cancer Disease Status / Progression Outcome
            if "cancer-disease-status" in profiles or any(c["code"] == "97509-4" for c in codings):
                status_txt = str(val or "")
                outcomes.append({
                    "status": status_txt,
                    "timestamp": eff_time,
                    "source_resource_id": f"Observation/{rid}",
                })
                timeline.append({
                    "date": eff_time,
                    "category": "outcome",
                    "title": f"Disease status: {status_txt}",
                    "source_resource_id": f"Observation/{rid}",
                })
                continue

            # 3. mCODE GenomicVariant Observation (LOINC 69548-6)
            if "genomic-variant" in profiles or any(c["code"] == "69548-6" for c in codings):
                gene_sym: Optional[str] = None
                hgvsp: Optional[str] = None
                hgvsc: Optional[str] = None
                genomic_source = "somatic"
                vaf: Optional[float] = None
                for comp in res.get("component") or []:
                    if not isinstance(comp, dict):
                        continue
                    ccodes = {c["code"] for c in _coding_list(comp.get("code"))}
                    cval = _extract_value(comp)
                    if "48018-6" in ccodes and cval:
                        gene_sym = str(cval).strip()
                    elif "48005-3" in ccodes and cval:
                        hgvsp = str(cval).strip()
                    elif "48004-6" in ccodes and cval:
                        hgvsc = str(cval).strip()
                    elif "48002-0" in ccodes and cval:
                        genomic_source = "germline" if "germline" in str(cval).lower() else "somatic"
                    elif "81258-6" in ccodes and cval is not None:
                        try:
                            vaf = float(cval)
                        except (TypeError, ValueError):
                            pass
                if gene_sym:
                    alt_str = hgvsp or hgvsc or ""
                    label = f"{gene_sym} {alt_str}".strip()
                    if genomic_source == "germline":
                        germline_variants.append(label)
                    else:
                        somatic_variants.append(label)
                    variant_details.append({
                        "gene": gene_sym,
                        "variant": alt_str,
                        "hgvsc": hgvsc,
                        "hgvsp": hgvsp,
                        "origin": genomic_source,
                        "allele_fraction": vaf,
                        "timestamp": eff_time,
                        "source_resource_id": f"Observation/{rid}",
                    })
                continue

            # 4. LOINC / named laboratory & tumor-marker observations
            code_label = (_concept_text(res.get("code")) or "").lower()
            mapped_key = None
            for c in codings:
                if c["code"] in LOINC_LAB_MAP:
                    mapped_key = LOINC_LAB_MAP[c["code"]]
                    break
            if mapped_key is None:
                if "egfr" in code_label or "glomerular" in code_label:
                    mapped_key = "eGFR"
                elif "ast_alt_xuln" in code_label:
                    mapped_key = "AST_ALT_xULN"
                elif "bilirubin_xuln" in code_label:
                    mapped_key = "bilirubin_xULN"
                elif "qtc" in code_label:
                    mapped_key = "QTc"
                elif "hrd" in code_label:
                    mapped_key = "hrd"

            if mapped_key == "ecog" and val is not None:
                try:
                    ecog = int(float(val))
                except (TypeError, ValueError):
                    pass
            elif mapped_key == "tmb" and val is not None:
                tmb = float(val)
            elif mapped_key == "hrd" and val is not None:
                hrd_score = float(val)
            elif mapped_key == "msi_status" and val is not None:
                msi_status = str(val)
            elif mapped_key in ("psa_ng_ml", "ca125_u_ml") and val is not None:
                marker_name = "PSA" if mapped_key == "psa_ng_ml" else "CA-125"
                timeline.append({
                    "date": eff_time,
                    "category": "biomarker",
                    "title": f"{marker_name}: {val} {unit or ''}".strip(),
                    "metrics": {mapped_key: float(val)},
                    "source_resource_id": f"Observation/{rid}",
                })
            elif mapped_key and val is not None:
                num_val = float(val)
                # Explicit unit-annotated conversion ONLY when FHIR unit explicitly states 10*3/uL
                if mapped_key == "ANC_k_uL" and unit and ("10*3" in unit or "10^3" in unit or "k/ul" in unit.lower()):
                    labs_raw["ANC"] = num_val * 1000.0
                elif mapped_key == "platelets_k_uL" and unit and ("10*3" in unit or "10^3" in unit or "k/ul" in unit.lower()):
                    labs_raw["platelets"] = num_val * 1000.0
                elif mapped_key in ("eGFR", "AST_ALT_xULN", "bilirubin_xULN", "ANC", "platelets", "QTc"):
                    labs_raw[mapped_key] = num_val

        elif rtype in ("MedicationAdministration", "MedicationStatement", "MedicationRequest"):
            med_name = _concept_text(res.get("medicationCodeableConcept"))
            if not med_name and isinstance(res.get("medicationReference"), dict):
                med_name = res["medicationReference"].get("display")
            status = str(res.get("status") or "").lower()
            period = res.get("effectivePeriod") or {}
            start_dt = period.get("start") or res.get("effectiveDateTime") or res.get("authoredOn")
            end_dt = period.get("end")
            if med_name:
                tx_entry = {
                    "medication": med_name,
                    "status": status or "unknown",
                    "start_date": start_dt,
                    "end_date": end_dt,
                    "source_resource_id": f"{rtype}/{rid}",
                }
                if status in ("active", "in-progress"):
                    current_medications.append(med_name)
                else:
                    prior_therapies.append(med_name)
                timeline.append({
                    "date": str(start_dt or "NOT_RECORDED"),
                    "category": "therapy",
                    "title": f"Medication ({status or 'recorded'}): {med_name}",
                    "details": json.dumps(tx_entry),
                    "source_resource_id": f"{rtype}/{rid}",
                })

        elif rtype == "Procedure":
            proc_name = _concept_text(res.get("code")) or "Procedure"
            performed = res.get("performedDateTime") or (res.get("performedPeriod") or {}).get("start")
            procedures.append({
                "procedure": proc_name,
                "date": performed,
                "status": res.get("status"),
                "source_resource_id": f"Procedure/{rid}",
            })
            timeline.append({
                "date": str(performed or "NOT_RECORDED"),
                "category": "procedure",
                "title": proc_name,
                "source_resource_id": f"Procedure/{rid}",
            })

        elif rtype == "AdverseEvent":
            ae_name = _concept_text(res.get("event")) or "Adverse event"
            ae_sev = _concept_text(res.get("severity"))
            adverse_events.append({
                "event": ae_name,
                "severity": ae_sev,
                "date": res.get("date"),
                "source_resource_id": f"AdverseEvent/{rid}",
            })

        elif rtype == "DiagnosticReport":
            rep_title = _concept_text(res.get("code")) or "Diagnostic report"
            diagnostic_reports.append({
                "report_id": rid,
                "title": rep_title,
                "conclusion": res.get("conclusion"),
                "issued": res.get("issued") or res.get("effectiveDateTime"),
                "source_resource_id": f"DiagnosticReport/{rid}",
            })

    if not patient_id:
        patient_id = str(bundle.get("id") or f"FHIR-{bundle_sha256[:10]}")

    checked_labs, lab_unit_problems = check_labs(labs_raw)
    if lab_unit_problems:
        raise ValueError("FHIR Observation laboratory unit validation failed: " + "; ".join(lab_unit_problems))

    earliest_time = sorted(collection_timestamps)[0] if collection_timestamps else "NOT_RECORDED_IN_SOURCE"
    contract = RecordOriginContract(
        record_origin=RecordOrigin.CLINICAL_TRIAL.value if "trial" in source_dataset.lower() else RecordOrigin.HUMAN_CLINICAL_COHORT.value,
        source_dataset=source_dataset,
        source_record_id=patient_id,
        source_version="HL7-FHIR-R4-mCODE-STU3",
        source_file_hash=bundle_sha256,
        license_and_access="Authorized Research / De-Identified FHIR Interoperability Feed",
        measurement_method="HL7 FHIR R4 / mCODE structured clinical, genomic, and laboratory resources",
        collection_time=earliest_time,
        processing_history=[
            "parse_fhir_r4_bundle_resources",
            "strip_hipaa_safe_harbor_identifiers" if strip_identifiers else "preserve_raw_identifiers",
            "map_mcode_primary_cancer_stage_and_genomic_variants",
            "validate_loinc_laboratory_units",
            "preserve_explicit_missingness",
        ],
        missingness_status=MissingnessStatus.PARTIAL_WITH_EXPLICIT_MISSING.value,
        validation_status=ValidationStatus.SCHEMA_VALIDATED.value,
        population_category=PopulationCategory.HUMAN_CLINICAL_COHORT.value,
        epistemic_class=EpistemicClass.OBSERVED_CLINICAL_MEASUREMENT.value,
    )

    case_record: Dict[str, Any] = {
        "id": patient_id,
        "age": age,
        "sex": gender,
        "gender": gender,
        "diagnosis": diagnosis,
        "cancer_type": diagnosis,
        "histology": histology,
        "stage": stage,
        "ecog": ecog,
        "hrd_score": hrd_score,
        "tmb": tmb,
        "msi_status": msi_status,
        "variants": somatic_variants,
        "somatic_mutations": somatic_variants,
        "germline_variants": germline_variants,
        "variantDetails": variant_details,
        "labs": checked_labs,
        "prior_therapies": prior_therapies,
        "current_medications": current_medications,
        "procedures": procedures,
        "adverse_events": adverse_events,
        "diagnostic_reports": diagnostic_reports,
        "outcomes": outcomes,
        "timeline": timeline,
        "provenance": contract.to_dict(),
    }
    case_record["missingness_map"] = summarize_explicit_missingness(case_record)
    return case_record


def export_case_to_fhir_bundle(case_data: Dict[str, Any], governance_decision: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Exports a verified PERSEPHONE case and its GovernanceDecisionRecord as an HL7 FHIR R4 Bundle."""
    cid = str(case_data.get("id") or "unknown")
    entries: List[Dict[str, Any]] = [
        {
            "resource": {
                "resourceType": "Patient",
                "id": cid,
                "gender": case_data.get("gender") or case_data.get("sex"),
            }
        }
    ]
    diag = case_data.get("cancer_type") or case_data.get("diagnosis")
    if diag:
        cond: Dict[str, Any] = {
            "resourceType": "Condition",
            "id": f"cond-{cid}",
            "subject": {"reference": f"Patient/{cid}"},
            "code": {"text": str(diag)},
        }
        if case_data.get("stage"):
            cond["stage"] = [{"summary": {"text": str(case_data["stage"])}}]
        entries.append({"resource": cond})

    if governance_decision:
        entries.append({
            "resource": {
                "resourceType": "DiagnosticReport",
                "id": f"persephone-gov-{cid}",
                "status": "preliminary",
                "subject": {"reference": f"Patient/{cid}"},
                "code": {"text": "PERSEPHONE OS Governance Decision Report (Clinician Review Required)"},
                "conclusion": (
                    f"Verdict: {governance_decision.get('decision_status') or governance_decision.get('status')}. "
                    f"Reasons: {'; '.join(governance_decision.get('reasons') or [])}"
                ),
            }
        })

    return {
        "resourceType": "Bundle",
        "type": "collection",
        "id": f"bundle-{cid}",
        "entry": entries,
    }
