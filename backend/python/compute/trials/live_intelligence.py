"""
ClinicalTrials.gov Operational Intelligence Plane Services for PERSEPHONE:
1. `TrialEligibilityService` — Evaluates normalized ClinicalTrials.gov protocols criterion-by-criterion
   using BM-13 deterministic allele/age/sex/lab/ECOG/stage rules + narrative missing-data extraction.
2. `EligibilitySafetyGate` — Enforces strict 3-state medical eligibility (`ELIGIBLE`, `INELIGIBLE`,
   `INDETERMINATE`), preserves recruitment status separately from medical eligibility, prevents
   confidence scores from overriding missing clinical inputs or exclusions, and requires clinician review.
3. `TrialEvidenceService` — Formats criterion-level evidence spans, missing data, unmet criteria,
   versioned protocol hashes, last verified timestamps, and ClinicalTrials.gov links.
4. `LiveClinicalTrialsIntelligence` — End-to-end pipeline:
   ClinicalTrials.gov Sync/Store -> Hybrid Retrieval -> Criterion Matcher -> Safety Gate -> Clinician Shortlist.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.python.compute.trials.eligibility_extractor import EligibilityExtractor
from backend.python.compute.trials.hybrid_retriever import TrialSearchService
from backend.python.compute.trials.live_connector import (
    ProtocolVersionStore,
    RECRUITING_STATUSES,
    TrialSyncService,
)
from backend.python.compute.trials.tri_state_matcher import (
    LAB_AND_SPECIAL_TESTS,
    NEGATION_CUES,
    retrieve_top_k_sentences,
)

logger = logging.getLogger("PERSEPHONE.Trials.LiveIntelligence")

_AGE_YEARS_RE = re.compile(r"(\d{1,3})\s*(?:Years?|Yrs?)", re.I)
_ECOG_MAX_RE = re.compile(r"ECOG[^.\n]{0,40}(?:<=|=<|0\s*[-–to]+\s*|less\s+than\s+or\s+equal\s+to\s*)([0-4])", re.I)
_EGFR_MIN_RE = re.compile(r"(?:eGFR|CrCl|creatinine\s+clearance)[^.\n]{0,40}(?:>=|=>|at\s+least)\s*(\d+(?:\.\d+)?)", re.I)
_ANC_MIN_RE = re.compile(r"(?:ANC|absolute\s+neutrophil)[^.\n]{0,40}(?:>=|=>)\s*(\d[\d,\.]*)", re.I)
_PLT_MIN_RE = re.compile(r"(?:platelets?)[^.\n]{0,40}(?:>=|=>)\s*(\d[\d,\.]*)", re.I)
_BILI_MAX_RE = re.compile(r"(?:bilirubin)[^.\n]{0,40}(?:<=|=<|>|>=)\s*(\d+(?:\.\d+)?)\s*(?:x\s*ULN|×\s*ULN|ULN)", re.I)

_CONDITION_ALIASES = {
    "nsclc": ("nsclc", "non-small cell lung", "non small cell lung", "lung adenocarcinoma", "lung squamous"),
    "breast": ("breast", "tnbc", "her2+", "hr+"),
    "ovarian": ("ovarian", "fallopian tube", "peritoneal"),
    "colorectal": ("colorectal", "colon", "rectal", "bowel"),
    "prostate": ("prostate", "crpc", "mcrpc"),
    "melanoma": ("melanoma", "cutaneous melanoma"),
    "pancreatic": ("pancreatic", "pdac", "pancreas"),
    "bladder": ("urothelial", "bladder"),
    "solid_tumor": ("solid tumor", "solid tumour", "advanced malignancies", "advanced cancer"),
}


def _parse_age_bound(age_str: str) -> Optional[int]:
    if not age_str:
        return None
    m = _AGE_YEARS_RE.search(str(age_str))
    return int(m.group(1)) if m else None


def _normalize_patient_profile(patient: Dict[str, Any]) -> Dict[str, Any]:
    raw_vars = patient.get("variants") or []
    genes = set()
    muts = set()
    gene_muts: Dict[str, set[str]] = {}
    variant_strings: List[str] = []

    for item in raw_vars:
        if isinstance(item, dict):
            g = str(item.get("gene") or "").strip().upper()
            alt_raw = item.get("alteration") or item.get("effect") or item.get("variant") or ""
            norm_alt = EligibilityExtractor.normalize_protein_change(alt_raw)
            if g:
                genes.add(g)
            if norm_alt:
                muts.add(norm_alt)
                if g:
                    gene_muts.setdefault(g, set()).add(norm_alt)
            variant_strings.append(f"{g} {norm_alt or alt_raw}".strip())
        elif isinstance(item, str):
            parts = item.strip().split()
            g = parts[0].upper() if parts else ""
            norm_alt = EligibilityExtractor.normalize_protein_change(parts[1]) if len(parts) >= 2 else ""
            if g:
                genes.add(g)
            if norm_alt:
                muts.add(norm_alt)
                gene_muts.setdefault(g, set()).add(norm_alt)
            variant_strings.append(item.strip())

    cancer_type = (
        patient.get("cancer_type") or patient.get("cancerType") or patient.get("diagnosis") or ""
    ).strip()
    labs = patient.get("labs") or patient.get("organ_function") or patient.get("organFunction") or {}
    prior = patient.get("prior_therapies")
    if prior is None:
        prior = patient.get("priorTherapies")

    # Build a synthetic structured note summary for evidence-span alignment when no free-text clinical note is given
    note = str(patient.get("clinical_note") or "").strip()
    if not note:
        note_parts = []
        if patient.get("age") is not None:
            note_parts.append(f"Patient age {patient['age']} years.")
        if patient.get("sex") or patient.get("gender"):
            note_parts.append(f"Biological sex: {patient.get('sex') or patient.get('gender')}.")
        if cancer_type or patient.get("stage"):
            note_parts.append(f"Diagnosis: {cancer_type or 'unspecified'} {patient.get('stage') or ''}.")
        if variant_strings:
            note_parts.append("Observed somatic variants: " + ", ".join(variant_strings) + ".")
        if patient.get("microsatellite_status") or patient.get("microsatelliteStatus"):
            note_parts.append(
                f"Microsatellite status: {patient.get('microsatellite_status') or patient.get('microsatelliteStatus')}."
            )
        if patient.get("ecog") is not None:
            note_parts.append(f"ECOG performance status: {patient['ecog']}.")
        if prior:
            note_parts.append("Prior therapies: " + ", ".join(str(x) for x in prior) + ".")
        if labs:
            lab_txt = ", ".join(f"{k}={v}" for k, v in labs.items() if v is not None)
            if lab_txt:
                note_parts.append(f"Laboratory values: {lab_txt}.")
        if patient.get("has_active_cns_metastases") is False:
            note_parts.append("No active untreated brain or CNS metastases.")
        elif patient.get("has_active_cns_metastases") is True:
            note_parts.append("Active untreated CNS / brain metastases present.")
        note = " ".join(note_parts)

    return {
        "raw": patient,
        "cancer_type": cancer_type.lower(),
        "diagnosis": str(patient.get("diagnosis") or "").lower(),
        "stage": str(patient.get("stage") or "").strip(),
        "age": patient.get("age"),
        "sex": (patient.get("sex") or patient.get("gender") or "").strip().lower() or None,
        "ecog": patient.get("ecog"),
        "labs": labs,
        "prior_therapies": [str(t).lower() for t in prior] if prior is not None else None,
        "msi": (patient.get("microsatellite_status") or patient.get("microsatelliteStatus") or "").strip().upper(),
        "genes": genes,
        "mutations": muts,
        "gene_muts": gene_muts,
        "variant_strings": variant_strings,
        "has_variants_field": bool(raw_vars) or ("variants" in patient),
        "has_active_cns_metastases": patient.get("has_active_cns_metastases"),
        "has_autoimmune_disease": patient.get("has_autoimmune_disease"),
        "clinical_note": note,
    }


class TrialEligibilityService:
    """
    Evaluates a patient profile against every individual inclusion and exclusion criterion
    of a normalized ClinicalTrials.gov protocol record (`INC-01..`, `EXC-01..`), producing
    criterion-level decisions in `{'SUPPORTED', 'VIOLATED', 'UNKNOWN'}` with patient evidence
    or explicit missing data.
    """

    @classmethod
    def _disease_matches_trial(cls, norm_pat: Dict[str, Any], protocol: Dict[str, Any]) -> Tuple[bool, str]:
        p_cancer = norm_pat["cancer_type"] or norm_pat["diagnosis"]
        if not p_cancer:
            return False, ""
        cond_blob = " ".join(
            list(protocol.get("conditions") or [])
            + [str(protocol.get("brief_title", "")), str(protocol.get("official_title", ""))]
        ).lower()
        if p_cancer in cond_blob:
            return True, f"Patient condition '{p_cancer}' matches trial conditions {protocol.get('conditions', [])[:3]}"
        # Basket study check
        if any(term in cond_blob for term in _CONDITION_ALIASES["solid_tumor"]):
            return True, "Protocol enrolls advanced solid tumors (basket eligibility)"
        for canonical, aliases in _CONDITION_ALIASES.items():
            if any(a in p_cancer for a in aliases) and any(a in cond_blob for a in aliases):
                return True, f"Patient histology ({canonical}) matches protocol conditions {protocol.get('conditions', [])[:3]}"
        return False, f"Condition mismatch: patient '{p_cancer}' vs protocol {protocol.get('conditions', [])[:3]}"

    @classmethod
    def evaluate_single_criterion(
        cls,
        norm_pat: Dict[str, Any],
        criterion: Dict[str, str],
        protocol: Dict[str, Any],
    ) -> Dict[str, Any]:
        cid = criterion["criterion_id"]
        ctype = criterion["type"]  # 'inclusion' | 'exclusion'
        text = criterion["text"]
        text_up = text.upper()
        text_low = text.lower()
        is_excl = ctype == "exclusion"

        base_record: Dict[str, Any] = {
            "criterion_id": cid,
            "type": ctype,
            "protocol_text": text,
            "evidence_source": "BM-13 Deterministic Rule + Clinical Evidence Extractor",
            "confidence": None,
        }

        # 1. Explicit Gene & Exact Allele Mutation Check (distinguish gene EGFR from renal eGFR!)
        text_for_genes = re.sub(r"\beGFR\b|\bEGFR\b(?=\s*(?:>=|=>|<=|<|>)\s*\d|\s*(?:mL|ml)/min)", " RENAL_GFR ", text)
        text_genes_up = text_for_genes.upper()
        mentioned_genes = [g for g in EligibilityExtractor.TARGET_GENES if re.search(rf"\b{g}\b", text_genes_up)]
        mentioned_muts = [m for m in EligibilityExtractor.TARGET_MUTATIONS if m.upper() in text_up]
        if mentioned_genes:
            if not norm_pat["has_variants_field"] or not norm_pat["genes"]:
                return {
                    **base_record,
                    "decision": "UNKNOWN",
                    "missing_data": [f"Molecular profiling for {', '.join(mentioned_genes)}"],
                    "patient_evidence": [],
                    "confidence": 0.90,
                }
            gene_hit = bool(norm_pat["genes"] & set(mentioned_genes))
            if not is_excl:
                if not gene_hit:
                    return {
                        **base_record,
                        "decision": "VIOLATED",
                        "patient_evidence": [f"Observed patient genes: {sorted(norm_pat['genes'])}"],
                        "missing_data": [],
                        "confidence": 0.96,
                    }
                if mentioned_muts:
                    has_exact_mut = any(m in norm_pat["mutations"] for m in mentioned_muts)
                    if not has_exact_mut:
                        return {
                            **base_record,
                            "decision": "VIOLATED",
                            "patient_evidence": [
                                f"Exact allele mismatch: protocol specifies {mentioned_muts}, patient has {norm_pat['variant_strings']}"
                            ],
                            "missing_data": [],
                            "confidence": 0.98,
                        }
                    return {
                        **base_record,
                        "decision": "SUPPORTED",
                        "patient_evidence": [f"Matched variant: {', '.join(norm_pat['variant_strings'])}"],
                        "missing_data": [],
                        "confidence": 0.97,
                    }
                return {
                    **base_record,
                    "decision": "SUPPORTED",
                    "patient_evidence": [f"Target gene match: {', '.join(sorted(norm_pat['genes'] & set(mentioned_genes)))}"],
                    "missing_data": [],
                    "confidence": 0.95,
                }
            else:
                # Exclusion clause mentioning gene/mutation (e.g., Exclude EGFR T790M or KRAS mutation)
                if gene_hit and (not mentioned_muts or any(m in norm_pat["mutations"] for m in mentioned_muts)):
                    return {
                        **base_record,
                        "decision": "VIOLATED",
                        "patient_evidence": [f"Excluded alteration present: {', '.join(norm_pat['variant_strings'])}"],
                        "missing_data": [],
                        "confidence": 0.95,
                    }
                return {
                    **base_record,
                    "decision": "SUPPORTED",
                    "patient_evidence": ["No excluded alteration recorded in sequenced panel"],
                    "missing_data": [],
                    "confidence": 0.90,
                }

        # 2. MSI-H / dMMR Check
        if re.search(r"\b(MSI-H|DMMR|MICROSATELLITE\s+INSTABILITY)\b", text_up):
            if not norm_pat["msi"]:
                return {
                    **base_record,
                    "decision": "UNKNOWN",
                    "missing_data": ["Microsatellite / MMR status (MSI-H / dMMR / MSS)"],
                    "patient_evidence": [],
                    "confidence": 0.92,
                }
            is_msi_h = norm_pat["msi"] in ("MSI-H", "DMMR")
            if (not is_excl and not is_msi_h) or (is_excl and is_msi_h):
                return {
                    **base_record,
                    "decision": "VIOLATED",
                    "patient_evidence": [f"Patient microsatellite status: {norm_pat['msi']}"],
                    "missing_data": [],
                    "confidence": 0.97,
                }
            return {
                **base_record,
                "decision": "SUPPORTED",
                "patient_evidence": [f"Microsatellite status satisfied: {norm_pat['msi']}"],
                "missing_data": [],
                "confidence": 0.96,
            }

        # 3. ECOG Performance Status Check (missing ECOG MUST remain UNKNOWN!)
        if re.search(r"\b(ECOG|PERFORMANCE\s+STATUS|KARNOFSKY)\b", text_up):
            if norm_pat["ecog"] is None:
                return {
                    **base_record,
                    "decision": "UNKNOWN",
                    "missing_data": ["ECOG performance status"],
                    "patient_evidence": [],
                    "confidence": 0.95,
                }
            m_ecog = _ECOG_MAX_RE.search(text)
            max_ecog = int(m_ecog.group(1)) if m_ecog else 2
            p_ecog = int(norm_pat["ecog"])
            if p_ecog <= max_ecog:
                return {
                    **base_record,
                    "decision": "SUPPORTED",
                    "patient_evidence": [f"ECOG {p_ecog} <= protocol ceiling {max_ecog}"],
                    "missing_data": [],
                    "confidence": 0.96,
                }
            return {
                **base_record,
                "decision": "VIOLATED",
                "patient_evidence": [f"ECOG {p_ecog} exceeds protocol ceiling {max_ecog}"],
                "missing_data": [],
                "confidence": 0.98,
            }

        # 4. Compound Laboratory & Organ Function Checks (missing labs MUST remain UNKNOWN!)
        labs = norm_pat["labs"]
        lab_violations: List[str] = []
        lab_missing: List[str] = []
        lab_supported: List[str] = []

        m_egfr = _EGFR_MIN_RE.search(text)
        if m_egfr or "egfr" in text_low or "creatinine clearance" in text_low:
            if labs.get("eGFR") is None:
                lab_missing.append("Renal function / eGFR or CrCl")
            else:
                cutoff = float(m_egfr.group(1)) if m_egfr else 30.0
                val = float(labs["eGFR"])
                if val >= cutoff:
                    lab_supported.append(f"eGFR {val} mL/min >= {cutoff}")
                else:
                    lab_violations.append(f"eGFR {val} mL/min < cutoff {cutoff}")

        m_anc = _ANC_MIN_RE.search(text)
        if m_anc or "neutrophil" in text_low or re.search(r"\banc\b", text_low):
            if labs.get("ANC") is None:
                lab_missing.append("Absolute neutrophil count (ANC)")
            else:
                cutoff = float(m_anc.group(1).replace(",", "")) if m_anc else 1500.0
                if cutoff < 20.0:
                    cutoff *= 1000.0
                val = float(labs["ANC"])
                if val >= cutoff:
                    lab_supported.append(f"ANC {val}/uL >= {cutoff}/uL")
                else:
                    lab_violations.append(f"ANC {val}/uL < minimum {cutoff}/uL")

        m_plt = _PLT_MIN_RE.search(text)
        if m_plt or "platelet" in text_low:
            if labs.get("platelets") is None:
                lab_missing.append("Platelet count")
            else:
                cutoff = float(m_plt.group(1).replace(",", "")) if m_plt else 75000.0
                if cutoff < 500.0:
                    cutoff *= 1000.0
                val = float(labs["platelets"])
                if val >= cutoff:
                    lab_supported.append(f"Platelets {val}/uL >= {cutoff}/uL")
                else:
                    lab_violations.append(f"Platelets {val}/uL < minimum {cutoff}/uL")

        m_bili = _BILI_MAX_RE.search(text)
        if m_bili or "bilirubin" in text_low or "hepatic" in text_low:
            if labs.get("bilirubin_xULN") is None:
                lab_missing.append("Serum bilirubin / hepatic panel")
            else:
                cutoff = float(m_bili.group(1)) if m_bili else 2.0
                val = float(labs["bilirubin_xULN"])
                if val <= cutoff:
                    lab_supported.append(f"Bilirubin {val}x ULN <= {cutoff}x ULN")
                else:
                    lab_violations.append(f"Bilirubin {val}x ULN > limit {cutoff}x ULN")

        if lab_violations:
            return {
                **base_record,
                "decision": "VIOLATED",
                "patient_evidence": lab_violations,
                "missing_data": [],
                "confidence": 0.96,
            }
        if lab_missing:
            return {
                **base_record,
                "decision": "UNKNOWN",
                "missing_data": lab_missing,
                "patient_evidence": lab_supported,
                "confidence": 0.94,
            }
        if lab_supported:
            return {
                **base_record,
                "decision": "SUPPORTED",
                "patient_evidence": lab_supported,
                "missing_data": [],
                "confidence": 0.96,
            }

        # 5. Active CNS / Brain Metastases Check
        if "brain metastas" in text_low or "cns metastas" in text_low or "central nervous system" in text_low:
            cns_flag = norm_pat["has_active_cns_metastases"]
            if cns_flag is None:
                return {
                    **base_record,
                    "decision": "UNKNOWN",
                    "missing_data": ["CNS / brain metastasis imaging status"],
                    "patient_evidence": [],
                    "confidence": 0.92,
                }
            if is_excl and cns_flag:
                return {
                    **base_record,
                    "decision": "VIOLATED",
                    "patient_evidence": ["Active untreated CNS/brain metastases recorded on case"],
                    "missing_data": [],
                    "confidence": 0.96,
                }
            return {
                **base_record,
                "decision": "SUPPORTED",
                "patient_evidence": ["No active untreated CNS metastases"],
                "missing_data": [],
                "confidence": 0.92,
            }

        # 6. Prior Therapy Requirements / Exclusions
        prior = norm_pat["prior_therapies"]
        if any(k in text_low for k in ("prior ", "previous ", "progressed on", "treatment-naive", "no prior")):
            if prior is None:
                return {
                    **base_record,
                    "decision": "UNKNOWN",
                    "missing_data": ["Prior systemic therapy history"],
                    "patient_evidence": [],
                    "confidence": 0.91,
                }
            if "platinum" in text_low:
                has_plat = any(k in pt for pt in prior for k in ("platinum", "carbo", "cisplatin", "oxaliplatin"))
                if not is_excl:
                    return {
                        **base_record,
                        "decision": "SUPPORTED" if has_plat else "VIOLATED",
                        "patient_evidence": [f"Prior therapies recorded: {prior or ['none']}"],
                        "missing_data": [],
                        "confidence": 0.92,
                    }
            if "osimertinib" in text_low:
                has_osi = any("osimertinib" in pt or "tagrisso" in pt for pt in prior)
                if not is_excl:
                    return {
                        **base_record,
                        "decision": "SUPPORTED" if has_osi else "VIOLATED",
                        "patient_evidence": [f"Prior therapies recorded: {prior or ['none']}"],
                        "missing_data": [],
                        "confidence": 0.93,
                    }
            if is_excl and ("no prior" not in text_low) and ("egfr" in text_low or "tki" in text_low):
                has_tki = any(k in pt for pt in prior for k in ("osimertinib", "erlotinib", "gefitinib", "afatinib", "tki"))
                if has_tki:
                    return {
                        **base_record,
                        "decision": "VIOLATED",
                        "patient_evidence": [f"Excluded prior EGFR TKI therapy detected: {prior}"],
                        "missing_data": [],
                        "confidence": 0.94,
                    }

        # 7. Disease Stage Check
        matched_stages = [s for s in EligibilityExtractor.STAGES if s.lower() in text_low]
        if matched_stages:
            if not norm_pat["stage"]:
                return {
                    **base_record,
                    "decision": "UNKNOWN",
                    "missing_data": [f"Clinical tumor stage ({'/'.join(matched_stages)})"],
                    "patient_evidence": [],
                    "confidence": 0.90,
                }
            p_st_low = norm_pat["stage"].lower()
            st_ok = any(s.lower() in p_st_low or p_st_low in s.lower() for s in matched_stages) or (
                "stage iv" in p_st_low and any(x in text_low for x in ("advanced", "metastatic", "stage iii"))
            )
            if not is_excl:
                return {
                    **base_record,
                    "decision": "SUPPORTED" if st_ok else "VIOLATED",
                    "patient_evidence": [f"Patient stage '{norm_pat['stage']}' vs protocol {matched_stages}"],
                    "missing_data": [],
                    "confidence": 0.91,
                }

        # 7b. Explicit Diagnosis / Histology Confirmation Inclusion Clause
        if not is_excl and any(k in text_low for k in ("histologically confirmed", "cytologically confirmed", "documented diagnosis", "diagnosed with")) or (
            not is_excl and len(text_low.split()) <= 10 and any(a in text_low for aliases in _CONDITION_ALIASES.values() for a in aliases)
        ):
            p_cancer = norm_pat["cancer_type"] or norm_pat["diagnosis"]
            if p_cancer:
                for canonical, aliases in _CONDITION_ALIASES.items():
                    if any(a in p_cancer for a in aliases) and any(a in text_low for a in aliases):
                        return {
                            **base_record,
                            "decision": "SUPPORTED",
                            "patient_evidence": [f"Histology/diagnosis confirmed: {norm_pat['diagnosis'] or norm_pat['cancer_type']}"],
                            "missing_data": [],
                            "confidence": 0.95,
                        }

        # 8. Specialized Unmentioned Serology / Cardiac / Consent Narrative Clauses -> UNKNOWN rather than silent pass!
        for lbl, pat in LAB_AND_SPECIAL_TESTS:
            if pat.search(text) and not pat.search(norm_pat["clinical_note"]):
                return {
                    **base_record,
                    "decision": "UNKNOWN",
                    "missing_data": [f"Clinical verification for {lbl.replace('_', ' ')}"],
                    "patient_evidence": [],
                    "confidence": 0.85,
                }

        # 9. Evidence-Span Alignment against patient summary narrative
        top_snip, sim, _ = retrieve_top_k_sentences(norm_pat["clinical_note"], text, k=2)
        if is_excl:
            if sim >= 0.40 and not NEGATION_CUES.search(top_snip):
                return {
                    **base_record,
                    "decision": "VIOLATED",
                    "patient_evidence": [top_snip],
                    "missing_data": [],
                    "confidence": round(min(0.88, 0.55 + sim * 0.4), 3),
                }
            return {
                **base_record,
                "decision": "UNKNOWN",
                "missing_data": [f"Confirm exclusion absent: {text[:90]}"],
                "patient_evidence": [top_snip] if sim >= 0.2 else [],
                "confidence": round(min(0.75, 0.4 + sim * 0.35), 3),
            }

        # Non-trivial unverified inclusion criterion -> UNKNOWN so high retrieval never auto-approves unverified clinical facts
        return {
            **base_record,
            "decision": "UNKNOWN",
            "missing_data": [f"Clinician verification needed: {text[:90]}"],
            "patient_evidence": [top_snip] if sim >= 0.25 else [],
            "confidence": round(min(0.75, 0.4 + sim * 0.35), 3),
        }

    @classmethod
    def evaluate_protocol(cls, patient: Dict[str, Any], protocol: Dict[str, Any]) -> Dict[str, Any]:
        norm_pat = _normalize_patient_profile(patient)
        elig = protocol.get("eligibility") or {}
        criteria_results: List[Dict[str, Any]] = []

        # A. Condition / Histology Gate (`SYS-COND`)
        cond_ok, cond_detail = cls._disease_matches_trial(norm_pat, protocol)
        if not norm_pat["cancer_type"] and not norm_pat["diagnosis"]:
            criteria_results.append({
                "criterion_id": "SYS-COND",
                "type": "inclusion",
                "decision": "UNKNOWN",
                "patient_evidence": [],
                "missing_data": ["Primary cancer diagnosis / histology"],
                "protocol_text": f"Protocol conditions: {', '.join(protocol.get('conditions') or []) or 'Unspecified'}",
                "evidence_source": "ClinicalTrials.gov conditionsModule",
                "confidence": 0.95,
            })
        else:
            criteria_results.append({
                "criterion_id": "SYS-COND",
                "type": "inclusion",
                "decision": "SUPPORTED" if cond_ok else "VIOLATED",
                "patient_evidence": [cond_detail],
                "missing_data": [],
                "protocol_text": f"Protocol conditions: {', '.join(protocol.get('conditions') or []) or 'Unspecified'}",
                "evidence_source": "ClinicalTrials.gov conditionsModule",
                "confidence": 0.97 if cond_ok else 0.98,
            })

        # B. Structured Age Bounds (`SYS-AGE`)
        min_age = _parse_age_bound(elig.get("minimum_age", ""))
        max_age = _parse_age_bound(elig.get("maximum_age", ""))
        if min_age is not None or max_age is not None:
            p_age = norm_pat["age"]
            if p_age is None:
                criteria_results.append({
                    "criterion_id": "SYS-AGE",
                    "type": "inclusion",
                    "decision": "UNKNOWN",
                    "patient_evidence": [],
                    "missing_data": ["Patient age"],
                    "protocol_text": f"Age range: {elig.get('minimum_age') or 'Any'} to {elig.get('maximum_age') or 'No max'}",
                    "evidence_source": "ClinicalTrials.gov eligibilityModule.minimumAge/maximumAge",
                    "confidence": 0.95,
                })
            else:
                age_val = int(p_age)
                age_ok = (min_age is None or age_val >= min_age) and (max_age is None or age_val <= max_age)
                criteria_results.append({
                    "criterion_id": "SYS-AGE",
                    "type": "inclusion",
                    "decision": "SUPPORTED" if age_ok else "VIOLATED",
                    "patient_evidence": [f"Patient age {age_val} years"],
                    "missing_data": [],
                    "protocol_text": f"Age range: {elig.get('minimum_age') or 'Any'} to {elig.get('maximum_age') or 'No max'}",
                    "evidence_source": "ClinicalTrials.gov eligibilityModule.minimumAge/maximumAge",
                    "confidence": 0.99,
                })

        # C. Structured Biological Sex (`SYS-SEX`)
        req_sex = str(elig.get("sex") or "ALL").strip().upper()
        if req_sex in ("FEMALE", "MALE"):
            if norm_pat["sex"] is None:
                criteria_results.append({
                    "criterion_id": "SYS-SEX",
                    "type": "inclusion",
                    "decision": "UNKNOWN",
                    "patient_evidence": [],
                    "missing_data": [f"Biological sex (protocol requires {req_sex})"],
                    "protocol_text": f"Eligible Sex: {req_sex}",
                    "evidence_source": "ClinicalTrials.gov eligibilityModule.sex",
                    "confidence": 0.95,
                })
            else:
                sex_ok = norm_pat["sex"].upper() == req_sex
                criteria_results.append({
                    "criterion_id": "SYS-SEX",
                    "type": "inclusion",
                    "decision": "SUPPORTED" if sex_ok else "VIOLATED",
                    "patient_evidence": [f"Patient sex: {norm_pat['sex']}"],
                    "missing_data": [],
                    "protocol_text": f"Eligible Sex: {req_sex}",
                    "evidence_source": "ClinicalTrials.gov eligibilityModule.sex",
                    "confidence": 0.99,
                })

        # D. Per-Criterion Evaluation over Normalized Inclusion & Exclusion Clauses
        all_clauses = list(elig.get("inclusion_criteria") or []) + list(elig.get("exclusion_criteria") or [])
        for clause in all_clauses:
            criteria_results.append(cls.evaluate_single_criterion(norm_pat, clause, protocol))

        return {"criteria": criteria_results, "patient_summary": norm_pat}


class EligibilitySafetyGate:
    """
    Aggregates criterion-level evidence into PERSEPHONE's strict three-state eligibility decision:
    - `ELIGIBLE`: Every evaluated required criterion is `SUPPORTED`, zero `VIOLATED`, zero `UNKNOWN`.
    - `INELIGIBLE`: >= 1 applicable criterion is `VIOLATED`.
    - `INDETERMINATE`: Zero `VIOLATED`, >= 1 `UNKNOWN` missing/unresolved criterion.

    Recruitment status (`RECRUITING` vs closed/completed) is tracked separately (`recruitment_eligible`)
    so closed trials cannot masquerade as open clinical referrals, and `human_review_required` is
    unconditionally `True`.
    """

    @staticmethod
    def apply_gate(protocol: Dict[str, Any], crit_eval: Dict[str, Any]) -> Dict[str, Any]:
        criteria = crit_eval.get("criteria") or []
        violated = [c for c in criteria if c["decision"] == "VIOLATED"]
        unknown = [c for c in criteria if c["decision"] == "UNKNOWN"]
        supported = [c for c in criteria if c["decision"] == "SUPPORTED"]

        if violated:
            eligibility = "INELIGIBLE"
        elif unknown:
            eligibility = "INDETERMINATE"
        elif supported:
            eligibility = "ELIGIBLE"
        else:
            eligibility = "INDETERMINATE"

        overall_status = str(protocol.get("overall_status") or "UNKNOWN").upper()
        recruitment_eligible = overall_status in RECRUITING_STATUSES

        reasons: List[str] = []
        unmet_criteria: List[str] = []
        unknown_reasons: List[str] = []

        for c in violated:
            ev = "; ".join(c.get("patient_evidence") or []) or c["protocol_text"][:100]
            msg = f"{c['criterion_id']}: {ev}"
            unmet_criteria.append(msg)
            reasons.append(msg)

        for c in unknown:
            missing_list = c.get("missing_data") or [c["protocol_text"][:90]]
            for m in missing_list:
                if m not in unknown_reasons:
                    unknown_reasons.append(m)
            reasons.extend(f"{m} is not available" for m in missing_list if f"{m} is not available" not in reasons)

        if not recruitment_eligible:
            reasons.append(f"Trial recruitment status is {overall_status} (not actively recruiting)")

        return {
            "nct_id": protocol["nct_id"],
            "eligibility": eligibility,
            "recruitment_status": overall_status,
            "recruitment_eligible": recruitment_eligible,
            "criteria": criteria,
            "supported_count": len(supported),
            "violated_count": len(violated),
            "unknown_count": len(unknown),
            "unmet_criteria": unmet_criteria,
            "unknown_criteria": unknown_reasons,
            "reasons": reasons,
            "human_review_required": True,
        }


class TrialEvidenceService:
    """Formats traceable clinician-facing shortlist records with protocol provenance and source URLs."""

    @staticmethod
    def format_shortlist_entry(
        protocol: Dict[str, Any],
        gated: Dict[str, Any],
        *,
        rank: int,
        patient_country: str = "",
        patient_city: str = "",
    ) -> Dict[str, Any]:
        locs = protocol.get("locations") or []
        p_ctry_l = (patient_country or "").strip().lower()
        p_city_l = (patient_city or "").strip().lower()
        local_sites = [
            f"{l.get('facility')} ({l.get('city')}, {l.get('country')})"
            for l in locs
            if (not p_ctry_l or p_ctry_l in str(l.get("country", "")).lower())
            and (not p_city_l or p_city_l in str(l.get("city", "")).lower())
        ]
        retr = protocol.get("retrieval") or {}
        return {
            "rank": rank,
            "nct_id": protocol["nct_id"],
            "title": protocol.get("brief_title") or protocol.get("official_title") or "",
            "official_title": protocol.get("official_title") or "",
            "phases": protocol.get("phases") or [],
            "overall_status": gated["recruitment_status"],
            "recruitment_eligible": gated["recruitment_eligible"],
            "eligibility": gated["eligibility"],
            "conditions": protocol.get("conditions") or [],
            "interventions": [iv.get("name") for iv in (protocol.get("interventions") or []) if iv.get("name")],
            "sponsor": protocol.get("sponsor") or "",
            "criteria": gated["criteria"],
            "summary_counts": {
                "supported": gated["supported_count"],
                "violated": gated["violated_count"],
                "unknown": gated["unknown_count"],
            },
            "reasons": gated["reasons"],
            "unmet_criteria": gated["unmet_criteria"],
            "unknown_criteria": gated["unknown_criteria"],
            "matched_sites": local_sites[:5],
            "total_sites": len(locs),
            "retrieval": retr,
            "source": "ClinicalTrials.gov",
            "source_api": protocol.get("source_api", "v2"),
            "source_url": protocol.get("source_url") or f"https://clinicaltrials.gov/study/{protocol['nct_id']}",
            "source_data_timestamp": protocol.get("source_data_timestamp", ""),
            "retrieved_at": protocol.get("retrieved_at", ""),
            "protocol_version": protocol.get("protocol_version", "UNSPECIFIED"),
            "content_hash": protocol.get("content_hash", ""),
            "last_verified": protocol.get("retrieved_at", ""),
            "human_review_required": True,
        }


class LiveClinicalTrialsIntelligence:
    """
    Unified orchestrator for PERSEPHONE ClinicalTrials.gov operational pipeline:
    `ClinicalTrialsGovClient / ProtocolVersionStore -> TrialSearchService (BM25 + Semantic + RRF + Rerank)
     -> TrialEligibilityService (BM-13 Criterion Matcher) -> EligibilitySafetyGate -> TrialEvidenceService`.
    """

    def __init__(
        self,
        store: Optional[ProtocolVersionStore] = None,
        sync_service: Optional[TrialSyncService] = None,
    ):
        self.store = store or ProtocolVersionStore()
        self.sync_service = sync_service or TrialSyncService(store=self.store)

    def ensure_populated(self, patient_or_query: Any = None, *, sync_live: bool = False) -> Dict[str, Any]:
        sync_info: Optional[Dict[str, Any]] = None
        if sync_live:
            q_cond = ""
            q_term = ""
            if isinstance(patient_or_query, dict):
                q_cond = str(patient_or_query.get("diagnosis") or patient_or_query.get("cancer_type") or patient_or_query.get("cancerType") or "")
                raw_v = patient_or_query.get("variants") or []
                if raw_v:
                    first_v = raw_v[0]
                    q_term = first_v.get("gene", "") if isinstance(first_v, dict) else str(first_v).split()[0]
            elif isinstance(patient_or_query, str):
                q_term = patient_or_query
            try:
                sync_info = self.sync_service.sync(condition=q_cond, term=q_term, page_size=25, max_pages=1)
            except Exception as exc:
                logger.warning(f"Live ClinicalTrials.gov sync skipped due to network/timeout ({exc}); falling back to versioned local store.")
                sync_info = {"sync_performed": False, "error": str(exc)}

        if self.store.get_sync_state()["current_protocols_count"] == 0:
            self.sync_service.seed_from_local_snapshot_if_empty()

        return sync_info or {"sync_performed": False, "registry_state": self.store.get_sync_state()}

    @staticmethod
    def _sort_key(entry: Dict[str, Any]) -> Tuple[int, int, int, int, float]:
        # Order clinician shortlist conservatively:
        # 1. Non-INELIGIBLE before INELIGIBLE
        # 2. Actively RECRUITING before closed
        # 3. ELIGIBLE before INDETERMINATE
        # 4. Higher supported-minus-unknown count, then retrieval RRF/cross-encoder score
        elig_rank = {"ELIGIBLE": 2, "INDETERMINATE": 1, "INELIGIBLE": 0}.get(entry["eligibility"], 0)
        is_not_inelig = 1 if entry["eligibility"] != "INELIGIBLE" else 0
        rec_rank = 1 if entry["recruitment_eligible"] else 0
        sc = entry["summary_counts"]
        net_support = sc["supported"] - sc["violated"] * 3
        rrf = float((entry.get("retrieval") or {}).get("rrf_score") or 0.0)
        return (is_not_inelig, rec_rank, elig_rank, net_support, rrf)

    def match_patient_live(
        self,
        patient: Dict[str, Any],
        *,
        filters: Optional[Dict[str, Any]] = None,
        top_k_retrieve: int = 20,
        top_k_shortlist: int = 10,
        sync_live: bool = False,
        retrieval_mode: str = "hybrid_rerank",
    ) -> Dict[str, Any]:
        sync_info = self.ensure_populated(patient, sync_live=sync_live)
        all_protocols = self.store.list_protocols(limit=500)
        search_res = TrialSearchService.search(
            all_protocols,
            patient,
            filters=filters,
            top_k=top_k_retrieve,
            rerank_top_n=min(60, max(20, len(all_protocols))),
            mode=retrieval_mode,
        )

        prelim_entries: List[Dict[str, Any]] = []
        for proto in search_res["candidates"]:
            crit_eval = TrialEligibilityService.evaluate_protocol(patient, proto)
            gated = EligibilitySafetyGate.apply_gate(proto, crit_eval)
            entry = TrialEvidenceService.format_shortlist_entry(
                proto,
                gated,
                rank=0,
                patient_country=str(patient.get("country") or ""),
                patient_city=str(patient.get("city") or ""),
            )
            prelim_entries.append(entry)

        prelim_entries.sort(key=self._sort_key, reverse=True)
        shortlist = prelim_entries[: int(top_k_shortlist)]
        for idx, item in enumerate(shortlist, 1):
            item["rank"] = idx

        counts = {
            "ELIGIBLE": sum(1 for x in prelim_entries if x["eligibility"] == "ELIGIBLE"),
            "INDETERMINATE": sum(1 for x in prelim_entries if x["eligibility"] == "INDETERMINATE"),
            "INELIGIBLE": sum(1 for x in prelim_entries if x["eligibility"] == "INELIGIBLE"),
            "RECRUITING_NON_INELIGIBLE": sum(
                1 for x in prelim_entries if x["recruitment_eligible"] and x["eligibility"] != "INELIGIBLE"
            ),
        }

        return {
            "shortlist": shortlist,
            "candidate_counts": counts,
            "total_protocols_in_live_store": len(all_protocols),
            "total_candidates_retrieved": len(search_res["candidates"]),
            "retrieval_metadata": {
                "mode": search_res["retrieval_mode"],
                "query_text": search_res.get("query_text", ""),
                "semantic_backend": search_res["semantic_backend"],
                "reranker_backend": search_res["reranker_backend"],
                "filter_relaxed": search_res["filter_relaxed"],
            },
            "sync_info": sync_info,
            "frozen_bm13_isolated": True,
            "human_review_required": True,
        }
