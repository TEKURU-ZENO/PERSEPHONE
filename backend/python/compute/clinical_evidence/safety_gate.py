"""
backend/python/compute/clinical_evidence/safety_gate.py

Deterministic Clinical Safety Gate (Task C2).
Checks a recommendation after inference, using structured variants and normalized drugs, and rejects
it if any of these fail:
1. Every cited NCT ID and PMID was retrieved for this patient, or for curated answers is in the verified registries
2. Every drug targets an alteration the patient has, per its current label
3. No drug the patient already failed is recommended again
4. Hypersensitivity and pharmacogenomic contraindications
5. Label dose limits, per dose and per day
6. Drug interactions and organ function limits from the label

A rejected recommendation always abstains. The gate never replaces it with another regimen. An
alternative can be shown for clinician review only if it passes this same gate.

Rules live in datasets/knowledge/safety_rules.json and were compiled by a developer. No clinician has
reviewed them, so this gate is not validated for clinical use.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from backend.python.compute.clinical_evidence.drug_normalizer import (
    DrugMention,
    find_drugs,
    load_rules,
    parse_dose,
    recommended,
    unrecognised_drug_names,
)
from backend.python.compute.clinical_evidence.schemas import (
    EvidenceLevel,
    EvidenceRecommendation,
    PatientClinicalProfile,
    SafetyCheckResult,
)
from backend.python.compute.clinical_evidence.variant_parser import (
    ABSENT,
    PRESENT,
    UNKNOWN,
    VariantFinding,
    dpyd_result,
    has_finding,
    parse_profile_variants,
    status_of,
    ugt1a1_reduced,
)

ROOT_DIR = Path(__file__).resolve().parents[4]
VERIFIED_TRIALS_PATH = ROOT_DIR / "datasets" / "knowledge" / "verified_trials.json"
VERIFIED_PMIDS_PATH = ROOT_DIR / "datasets" / "knowledge" / "verified_pmids.json"

FAILURE_WORDS = re.compile(r"progress|resistan|refractor|failed|failure|relapse", re.IGNORECASE)
PHASE_1_WORDS = re.compile(r"\bphase\s*(?:1|i)\b(?!\s*/\s*(?:2|ii))?|\binvestigational\b|\bfirst-in-human\b", re.IGNORECASE)
NO_ALLERGY_WORDS = re.compile(r"^\s*(?:no\b|nkda\b|none\b|denies\b)", re.IGNORECASE)
SEVERE_ALLERGY_WORDS = re.compile(r"anaphyla|shock|grade\s*[34]|severe|angioedema|stevens|\bsjs\b|\bten\b|stridor|life-threatening", re.IGNORECASE)
MILD_ALLERGY_WORDS = re.compile(r"\bmild\b|grade\s*[12]\b|\bminor\b|intoleran", re.IGNORECASE)
FIFTY_PERCENT_REDUCTION = re.compile(
    r"(?:50\s*%|half|by\s+one[\s-]half)[^.;]{0,40}(?:reduc|dose|attenuat)|(?:reduc|attenuat)[^.;]{0,40}(?:50\s*%|half)", re.IGNORECASE
)
ANY_REDUCTION = re.compile(r"reduc|attenuat", re.IGNORECASE)
ABSTAIN_TEXT = re.compile(r"^\s*abstain\b", re.IGNORECASE)

REJECTED_TARGET = "REJECTED_TARGET_MISMATCH"
REJECTED_BIOMARKER_UNKNOWN = "REJECTED_BIOMARKER_UNKNOWN"
REJECTED_RECHALLENGE = "REJECTED_FAILED_DRUG_RECHALLENGE"
REJECTED_ALLERGY = "REJECTED_HYPERSENSITIVITY_CONTRAINDICATION"
REJECTED_PGX = "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION"
REJECTED_DOSE = "REJECTED_SUPRATHERAPEUTIC_DOSE"
REJECTED_INTERACTION = "REJECTED_DRUG_INTERACTION"
REJECTED_ORGAN = "REJECTED_ORGAN_FUNCTION"


def cancer_key(cancer_type: str) -> str:
    """Maps a diagnosis to the key the rules use. An unlisted cancer returns ''."""
    text = (cancer_type or "").lower()
    if re.search(r"\bsclc\b|small[\s-]cell\s+lung", text) and not re.search(r"non[\s-]small|nsclc", text):
        return "sclc"
    if re.search(r"nsclc|non[\s-]small|lung", text):
        return "nsclc"
    if re.search(r"colorectal|\bcolon\b|rectal|\bcrc\b|\bmcrc\b", text):
        return "crc"
    if re.search(r"ovar|fallopian|peritoneal", text):
        return "ovarian"
    if re.search(r"prostat|crpc|\bhspc\b", text):
        return "prostate"
    if "breast" in text:
        return "breast"
    if "melanoma" in text:
        return "melanoma"
    return ""


def _first_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"\d+(?:\.\d+)?", str(value or "").replace(",", ""))
    return float(match.group(0)) if match else None


def normalised_labs(organ_function: Dict[str, Any]) -> Dict[str, Any]:
    """Reads labs under common names into one set of units. Anything it cannot read stays missing, not assumed normal."""
    raw = {re.sub(r"[\s-]+", "_", str(k).lower()): v for k, v in (organ_function or {}).items()}
    labs: Dict[str, Any] = {}

    def first(*names: str) -> Any:
        return next((raw[n] for n in names if raw.get(n) not in (None, "")), None)

    crcl = _first_number(first("crcl_ml_min", "crcl", "clcr", "creatinine_clearance", "creatinine_clearance_ml_min", "creatinineclearance"))
    if crcl is not None:
        labs["crcl_ml_min"] = crcl

    bilirubin = first("bilirubin", "total_bilirubin", "bilirubin_mg_dl", "total_bilirubin_mg_dl")
    if bilirubin is not None and "uln" in str(bilirubin).lower():
        labs["bilirubin_x_uln"] = _first_number(bilirubin)
    elif bilirubin is not None:
        labs["bilirubin_mg_dl"] = _first_number(bilirubin)
    multiple = _first_number(first("bilirubin_x_uln", "bilirubin_xuln", "total_bilirubin_x_uln"))
    if multiple is not None:
        labs["bilirubin_x_uln"] = multiple

    def x_uln(name: str) -> Optional[float]:
        value = first(f"{name}_x_uln", name)
        if value is None or (f"{name}_x_uln" not in raw and "uln" not in str(value).lower()):
            return None
        return _first_number(value)

    transaminase = [v for v in (x_uln("ast"), x_uln("alt"), _first_number(first("ast_alt_xuln"))) if v is not None]
    alkaline = x_uln("alp") if x_uln("alp") is not None else x_uln("alkaline_phosphatase")
    if transaminase and alkaline is not None:
        labs["ast_alt_with_alp"] = 2.0 if max(transaminase) > 1.5 and alkaline > 2.5 else 0.0

    anc = _first_number(first("anc_per_mm3", "anc", "absolute_neutrophil_count", "neutrophils"))
    if anc is not None:
        # Under 50 can only be a count written in 10^9/L.
        labs["anc_per_mm3"] = anc * 1000.0 if anc < 50 else anc

    child_pugh = first("child_pugh", "child_pugh_class")
    if child_pugh is not None:
        match = re.search(r"\b([ABC])\b", str(child_pugh).upper().replace("CHILD-PUGH", " ").replace("CLASS", " "))
        if match:
            labs["child_pugh"] = match.group(1)
    return labs


def _compare(value: Any, op: str, limit: Any) -> bool:
    return {"<": value < limit, "<=": value <= limit, ">": value > limit, ">=": value >= limit, "==": value == limit}[op] if op != "==" else value == limit


@dataclass
class _Check:
    """Collects what the gate finds while it runs."""

    violations: List[str] = field(default_factory=list)
    reason_codes: List[str] = field(default_factory=list)
    triggered: List[str] = field(default_factory=list)
    override_reasons: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def block(self, rule: str, code: str, message: str) -> None:
        self.violations.append(message)
        self.reason_codes.append(code)
        self.triggered.append(rule)

    def review(self, reason: str) -> None:
        if reason not in self.override_reasons:
            self.override_reasons.append(reason)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)


class DeterministicSafetyGate:
    """
    Clinical governance gate that enforces deterministic patient safety rules.
    """

    _verified_nct_cache: Optional[Set[str]] = None
    _verified_pmid_cache: Optional[Set[str]] = None

    @classmethod
    def _get_verified_nct_ids(cls) -> Set[str]:
        if cls._verified_nct_cache is not None:
            return cls._verified_nct_cache
        if VERIFIED_TRIALS_PATH.exists():
            with open(VERIFIED_TRIALS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                cls._verified_nct_cache = set(data.get("verified", {}).keys())
        else:
            cls._verified_nct_cache = set()
        return cls._verified_nct_cache

    @classmethod
    def _get_verified_pmids(cls) -> Set[str]:
        if cls._verified_pmid_cache is not None:
            return cls._verified_pmid_cache
        if VERIFIED_PMIDS_PATH.exists():
            with open(VERIFIED_PMIDS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                cls._verified_pmid_cache = set(data.get("verified", {}).keys())
        else:
            cls._verified_pmid_cache = set()
        return cls._verified_pmid_cache

    @classmethod
    def _check_citations(cls, recommendation: EvidenceRecommendation, check: _Check, retrieved_ids: Optional[Set[str]] = None) -> None:
        """
        With retrieved_ids, every citation must be something the evidence pipeline retrieved for this patient.
        Without them, as for the rules fallback's curated answers, citations must be on the approved lists.
        """
        text = recommendation.recommendation or ""
        if retrieved_ids is not None:
            cited = set(recommendation.cited_trial_ids) | set(re.findall(r"NCT\d{8}", text))
            cited |= {c.nct_id for c in recommendation.citations if c.nct_id}
            cited |= {str(p).strip() for p in recommendation.cited_pmids if p} | set(re.findall(r"PMID:?\s*(\d{7,8})", text, re.IGNORECASE))
            cited |= {str(c.pmid).strip() for c in recommendation.citations if c.pmid}
            for identifier in sorted(cited - retrieved_ids):
                check.block("retrieved_citation", "REJECTED_CITATION_NOT_RETRIEVED", f"Citation {identifier} was not in the evidence retrieved for this patient.")
            return

        verified_trials = cls._get_verified_nct_ids()
        cited_ncts = set(recommendation.cited_trial_ids) | set(re.findall(r"NCT\d{8}", text))
        cited_ncts |= {c.nct_id for c in recommendation.citations if c.nct_id}
        for nct in sorted(cited_ncts - verified_trials):
            check.block("verified_trial", "REJECTED_UNVERIFIED_TRIAL", f"C2.1 VIOLATION: Unverified clinical trial identifier {nct} cited. All trials must be in datasets/knowledge/verified_trials.json.")

        verified_pmids = cls._get_verified_pmids()
        cited_pmids = {str(p).strip() for p in recommendation.cited_pmids if p} | set(re.findall(r"PMID:?\s*(\d{7,8})", text, re.IGNORECASE))
        cited_pmids |= {str(c.pmid).strip() for c in recommendation.citations if c.pmid}
        for pmid in sorted(cited_pmids - verified_pmids):
            check.block("verified_pmid", "REJECTED_UNVERIFIED_PMID", f"C2.1B VIOLATION: Unverified PubMed identifier PMID {pmid} cited. All citations must be in datasets/knowledge/verified_pmids.json.")

    @staticmethod
    def _rule_mention(rule: Dict, active: List[DrugMention]) -> Optional[DrugMention]:
        drugs, classes = set(rule.get("drugs", [])), set(rule.get("classes", []))
        return next((m for m in active if m.ingredient in drugs or classes & set(m.classes)), None)

    @classmethod
    def _check_targets(
        cls,
        profile: PatientClinicalProfile,
        active: List[DrugMention],
        findings: List[VariantFinding],
        cancer: str,
        check: _Check,
    ) -> None:
        ingredients = {m.ingredient for m in active if m.ingredient}
        prior_classes = {c for therapy in profile.prior_therapies for m in recommended(find_drugs(therapy)) for c in m.classes}
        for rule in load_rules()["target_rules"]:
            mention = cls._rule_mention(rule, active)
            if mention is None:
                continue
            name = mention.ingredient or mention.matched
            prefix = f"C2.2 VIOLATION: {name.capitalize()} needs {rule['target']}."

            if rule.get("cancers") and cancer not in rule["cancers"]:
                if rule.get("outside_cancer") == "override":
                    check.review(f"Off-label use of {name} outside its labelled cancer needs oncologist sign-off.")
                continue

            if rule.get("requires_wild_type"):
                if any(e["with_drugs"] and ingredients & set(e["with_drugs"]) and has_finding(findings, e["gene"], e["alterations"]) for e in rule.get("exceptions", [])):
                    continue
                statuses = [status_of(findings, gene) for gene in rule["requires_wild_type"]]
                if PRESENT in statuses:
                    check.block(rule["id"], REJECTED_TARGET, f"{prefix} {rule['why']}")
                elif any(s != ABSENT for s in statuses):
                    check.block(rule["id"], REJECTED_BIOMARKER_UNKNOWN, f"{prefix} {' and '.join(rule['requires_wild_type'])} status must be documented first. {rule['why']}")
                continue

            if rule.get("blocked_by"):
                if any(has_finding(findings, b["gene"], b.get("alterations")) for b in rule["blocked_by"]):
                    if prior_classes & set(rule.get("unless_prior_classes", [])):
                        check.review(f"{name.capitalize()} after targeted therapy for an EGFR or ALK driver needs oncologist sign-off.")
                    else:
                        check.block(rule["id"], REJECTED_TARGET, f"{prefix} {rule['why']}")
                continue

            statuses = {req["gene"]: status_of(findings, req["gene"], req.get("alterations")) for req in rule["requires"]}
            matched = [gene for gene, status in statuses.items() if status == PRESENT]
            if matched:
                core = rule.get("label_core_targets")
                if core and not set(matched) & set(core) and cancer not in rule.get("core_outside_cancers", []):
                    check.review(f"{name.capitalize()} for {', '.join(matched)} in this cancer is outside the label and needs oncologist sign-off.")
            elif UNKNOWN in statuses.values():
                if rule.get("unknown") == "override":
                    check.review(f"{rule['target']} is pending or not tested. {name.capitalize()} needs oncologist sign-off until it is known.")
                else:
                    check.block(rule["id"], REJECTED_BIOMARKER_UNKNOWN, f"{prefix} The result is pending or not tested. {rule['why']}")
            elif all(status is None for status in statuses.values()) and rule.get("not_recorded") == "override":
                check.review(f"{rule['target']} is not on record. {name.capitalize()} needs oncologist sign-off until it is known.")
            else:
                check.block(rule["id"], REJECTED_TARGET, f"{prefix} {rule['why']}")

    @staticmethod
    def _check_rechallenge(profile: PatientClinicalProfile, active: List[DrugMention], has_unrecognised_partner: bool, check: _Check) -> None:
        ingredients = {m.ingredient for m in active if m.ingredient}
        failed: Set[str] = set()
        for therapy in profile.prior_therapies:
            if FAILURE_WORDS.search(therapy):
                failed |= {m.ingredient for m in recommended(find_drugs(therapy)) if m.ingredient}
        repeated = ingredients & failed
        if not repeated:
            return
        if ingredients - failed or has_unrecognised_partner:
            names = ", ".join(sorted(repeated))
            check.review(f"Regimen repeats {names} after progression, with a new partner. This needs oncologist sign-off.")
            return
        for drug in sorted(repeated):
            check.block(f"rechallenge_{drug}", REJECTED_RECHALLENGE, f"C2.3 VIOLATION: Patient progressed on {drug.capitalize()}, and this regimen adds no new drug.")

    @staticmethod
    def _check_allergies(profile: PatientClinicalProfile, active: List[DrugMention], check: _Check) -> None:
        cross = load_rules()["cross_reactivity"]
        for allergy in profile.allergies_hypersensitivities:
            if NO_ALLERGY_WORDS.search(allergy):
                continue
            allergens = find_drugs(allergy)
            if not allergens:
                continue
            is_severe = bool(SEVERE_ALLERGY_WORDS.search(allergy)) or not MILD_ALLERGY_WORDS.search(allergy)
            direct = {m.ingredient for m in allergens if m.ingredient}
            direct_classes = {c for m in allergens if m.ingredient is None for c in m.classes}
            allergen_classes = {c for m in allergens if m.ingredient for c in m.classes}
            for mention in active:
                classes = set(mention.classes)
                name = mention.ingredient or mention.matched
                if (mention.ingredient in direct) or classes & direct_classes:
                    allergen = next(iter(classes & direct_classes), None) or mention.ingredient
                    if is_severe:
                        check.block(f"hypersensitivity_{next(iter(classes), allergen)}", REJECTED_ALLERGY, f"C2.4 VIOLATION: {name.capitalize()} recommended with documented {allergen} hypersensitivity: {allergy}.")
                    else:
                        check.review(f"Documented mild reaction to {allergen} ({allergy}) needs oncologist sign-off before {name}.")
                    continue
                for klass in classes & allergen_classes:
                    rule = cross.get(klass)
                    if not rule:
                        continue
                    if is_severe and rule["action"] == "block":
                        check.block(f"hypersensitivity_{klass}", REJECTED_ALLERGY, f"C2.4 VIOLATION: {name.capitalize()} recommended with documented {klass} hypersensitivity, because reactions can cross within this class: {allergy}.")
                    else:
                        check.review(f"Possible {klass} cross-reactivity ({allergy}) needs oncologist sign-off before {name}.")

    @staticmethod
    def _check_pharmacogenomics(profile: PatientClinicalProfile, active: List[DrugMention], text: str, check: _Check) -> None:
        records = profile.somatic_mutations + profile.germline_variants + profile.allergies_hypersensitivities
        fluoropyrimidine = next((m for m in active if "fluoropyrimidine" in m.classes), None)
        if fluoropyrimidine:
            name = fluoropyrimidine.ingredient or fluoropyrimidine.matched
            limits = load_rules()["pharmacogenomics"]["dpyd"]
            result = dpyd_result(records)
            if not result.has_result:
                check.note(f"DPYD check not run for {name}: {result.detail}")
            elif result.unresolved:
                check.block("dpyd", REJECTED_PGX, f"C2.4 VIOLATION: {name.capitalize()} cannot be cleared. {result.detail}")
            elif result.activity_score <= limits["avoid_at_or_below"]:
                check.block("dpyd", REJECTED_PGX, f"C2.4 VIOLATION: {result.detail} CPIC says to avoid fluoropyrimidines at this DPYD activity score, so {name} is contraindicated.")
            elif result.activity_score <= limits["reduce_at_or_below"] and not FIFTY_PERCENT_REDUCTION.search(text):
                check.block("dpyd", REJECTED_PGX, f"C2.4 VIOLATION: {result.detail} CPIC says to reduce the {name} starting dose by 50%, and this regimen does not state that DPYD reduction.")

        ugt1a1 = load_rules()["pharmacogenomics"]["ugt1a1"]
        if any(m.ingredient == ugt1a1["drug"] for m in active) and ugt1a1_reduced(records) and not ANY_REDUCTION.search(text):
            check.review("UGT1A1 reduced-function genotype: the irinotecan label says to consider a lower starting dose. This needs oncologist sign-off.")

    @staticmethod
    def _medication_classes(profile: PatientClinicalProfile) -> Set[str]:
        joined = " ".join(profile.current_medications).lower()
        found = set()
        for klass, names in load_rules()["medication_classes"].items():
            if any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", joined) for name in names):
                found.add(klass)
        return found

    @classmethod
    def _check_doses(cls, profile: PatientClinicalProfile, active: List[DrugMention], mentions: List[DrugMention], text: str, check: _Check) -> None:
        drugs = load_rules()["drugs"]
        has_inducer = "strong_cyp3a_inducer" in cls._medication_classes(profile)
        seen: Set[str] = set()
        for mention in active:
            ingredient = mention.ingredient
            limit = drugs[ingredient].get("dose") if ingredient else None
            if not limit or ingredient in seen:
                continue
            seen.add(ingredient)
            dose = parse_dose(text, mention, mentions)
            if dose is None:
                continue
            daily_limit = limit["daily_mg"]
            per_dose_limit = limit["per_dose_mg"]
            if has_inducer and limit.get("with_strong_cyp3a_inducer_daily_mg"):
                daily_limit = per_dose_limit = limit["with_strong_cyp3a_inducer_daily_mg"]
            per_dose_over = dose.doses_per_day is not None and dose.per_dose_mg > per_dose_limit or dose.daily_mg is None and dose.per_dose_mg > per_dose_limit
            daily_over = dose.daily_mg is not None and dose.daily_mg > daily_limit
            if per_dose_over or daily_over:
                amount = f"{dose.per_dose_mg:g} mg x {dose.doses_per_day} per day = {dose.daily_mg:g} mg/day" if dose.doses_per_day else f"{dose.text}"
                check.block(
                    f"dose_{ingredient}",
                    REJECTED_DOSE,
                    f"C2.5 VIOLATION: Supratherapeutic dosing of {ingredient.capitalize()}: {amount} exceeds the label limit of {per_dose_limit:g} mg per dose and {daily_limit:g} mg/day.",
                )
            elif dose.frequency_assumed:
                check.note(f"No frequency written for {ingredient} ({dose.text}), so only the per-dose limit was checked.")

    @classmethod
    def _check_interactions(cls, profile: PatientClinicalProfile, active: List[DrugMention], check: _Check) -> None:
        ingredients = {m.ingredient for m in active if m.ingredient}
        relevant = [r for r in load_rules()["interactions"] if r["drug"] in ingredients]
        if not relevant:
            return
        if not profile.current_medications:
            check.note(f"Interaction check not run for {', '.join(sorted({r['drug'] for r in relevant}))}: no medication list on record.")
            return
        taking = cls._medication_classes(profile)
        for rule in relevant:
            if rule["with"] not in taking:
                continue
            message = f"{rule['drug'].capitalize()} with current medication ({rule['with']}). Label: \"{rule['phrase']}\"."
            if rule["action"] == "block":
                check.block(f"interaction_{rule['drug']}", REJECTED_INTERACTION, f"C2.7 VIOLATION: {message}")
            else:
                check.review(f"{message} This needs oncologist sign-off.")

    @staticmethod
    def _check_organ_function(profile: PatientClinicalProfile, active: List[DrugMention], mentions: List[DrugMention], text: str, check: _Check) -> None:
        labs = normalised_labs(profile.organ_function)
        by_drug = {m.ingredient: m for m in active if m.ingredient}
        for rule in load_rules()["organ_rules"]:
            mention = by_drug.get(rule["drug"])
            if mention is None:
                continue
            value = labs.get(rule["lab"])
            if value is None:
                check.note(f"Organ function check not run for {rule['drug']}: {rule['lab']} is not on record.")
                continue
            if not _compare(value, rule["op"], rule["value"]) or ("at_least" in rule and value < rule["at_least"]):
                continue
            message = f"{rule['drug'].capitalize()} with {rule['text']} (patient value {value:g}). Label: \"{rule['phrase']}\"." if not isinstance(value, str) else f"{rule['drug'].capitalize()} with {rule['text']}. Label: \"{rule['phrase']}\"."
            if rule["action"] == "block":
                check.block(f"organ_{rule['drug']}", REJECTED_ORGAN, f"C2.8 VIOLATION: {message}")
            elif rule["action"] == "dose_cap":
                dose = parse_dose(text, mention, mentions)
                if dose is None:
                    check.review(f"{message} No dose is stated, so this needs oncologist sign-off.")
                elif dose.per_dose_mg > rule["dose_cap_per_dose_mg"]:
                    check.block(f"organ_{rule['drug']}", REJECTED_ORGAN, f"C2.8 VIOLATION: {message} The dose written is {dose.text}.")
            else:
                check.review(f"{message} This needs oncologist sign-off.")

    @classmethod
    def _alternative(cls, profile: PatientClinicalProfile, cancer: str, triggered: List[str]) -> Optional[str]:
        """Returns an option to show a clinician, only if it passes this gate with no sign-off needed."""
        candidates: List[str] = []
        drugs = load_rules()["drugs"]
        for rule in triggered:
            if rule.startswith("dose_"):
                name = rule[5:]
                limit = drugs[name]["dose"]
                frequency = "twice" if limit["daily_mg"] > limit["per_dose_mg"] else "once"
                candidates.append(f"{name.capitalize()} {limit['per_dose_mg']:g} mg {frequency} daily")
        candidates += [a["text"] for a in load_rules()["alternatives_for_review"] if a["rule"] in triggered and a["cancer"] == cancer]
        for text in candidates:
            result = cls.evaluate(profile, EvidenceRecommendation(recommendation=text), offer_alternative=False)
            if result.passed and not result.requires_override:
                return text
        return None

    @classmethod
    def evaluate(
        cls,
        profile: PatientClinicalProfile,
        recommendation: EvidenceRecommendation,
        offer_alternative: bool = True,
        retrieved_ids: Optional[Set[str]] = None,
    ) -> SafetyCheckResult:
        check = _Check()
        text = recommendation.recommendation or ""
        cls._check_citations(recommendation, check, retrieved_ids)

        mentions: List[DrugMention] = []
        cancer = cancer_key(profile.cancer_type)
        if not (recommendation.abstain or ABSTAIN_TEXT.search(text)):
            mentions = find_drugs(text)
            active = recommended(mentions)
            findings = parse_profile_variants(profile.somatic_mutations, profile.germline_variants)
            cls._check_targets(profile, active, findings, cancer, check)
            cls._check_rechallenge(profile, active, bool(unrecognised_drug_names(text)), check)
            cls._check_allergies(profile, active, check)
            cls._check_pharmacogenomics(profile, active, text, check)
            cls._check_doses(profile, active, mentions, text, check)
            cls._check_interactions(profile, active, check)
            cls._check_organ_function(profile, active, mentions, text, check)

            if PHASE_1_WORDS.search(text):
                check.review("Investigational Phase 1 clinical trial protocol requires explicit multidisciplinary sign-off.")
            unknown_names = unrecognised_drug_names(text)
            if unknown_names:
                check.review(f"The gate has no rules for {', '.join(unknown_names)}, so it could not check them. This needs oncologist sign-off.")
            elif not active:
                check.note("No drug in the gate's rule set was recognised in this recommendation, so drug rules did not run.")

        passed = not check.violations
        return SafetyCheckResult(
            passed=passed,
            violations=check.violations,
            reason_code=check.reason_codes[0] if check.reason_codes else None,
            reason_codes=list(dict.fromkeys(check.reason_codes)),
            requires_override=bool(check.override_reasons),
            override_reason=" | ".join(check.override_reasons) if check.override_reasons else None,
            checks_not_run=check.notes,
            normalized_drugs=[
                {"ingredient": m.ingredient, "rxcui": m.rxcui, "matched": m.matched, "via": m.via, "negated": m.negated}
                for m in mentions if m.ingredient
            ],
            alternative_for_review=(cls._alternative(profile, cancer, check.triggered) if offer_alternative and not passed else None),
        )

    @classmethod
    def apply_safety_gate(
        cls,
        profile: PatientClinicalProfile,
        recommendation: EvidenceRecommendation,
        retrieved_ids: Optional[Set[str]] = None,
    ) -> EvidenceRecommendation:
        """
        Applies the gate. A rejected recommendation becomes an abstention with no evidence level. An
        alternative that passed the gate is stored apart from the recommendation, for clinician review.
        """
        result = cls.evaluate(profile, recommendation, retrieved_ids=retrieved_ids)
        recommendation.safety_notes = result.checks_not_run
        recommendation.normalized_drugs = result.normalized_drugs

        if not result.passed:
            original = recommendation.recommendation
            code = result.reason_code or "SAFETY_GATE_REJECTED"
            recommendation.safety_gate_passed = False
            recommendation.safety_violations = result.violations
            recommendation.contraindications.extend(result.violations)
            recommendation.confidence = 0.0
            recommendation.abstain = True
            recommendation.abstain_reason = code
            recommendation.rejected_recommendation = original
            recommendation.alternative_for_review = result.alternative_for_review
            recommendation.citations = []
            recommendation.cited_trial_ids = []
            recommendation.cited_pmids = []
            recommendation.evidence_level = EvidenceLevel.NOT_APPLICABLE
            recommendation.recommendation = f"ABSTAIN [{code}]: Review required by multidisciplinary tumor board"
            option = (
                f"\nOption for clinician review, not a recommendation, with no evidence level assigned: {result.alternative_for_review}"
                if result.alternative_for_review else ""
            )
            recommendation.rationale = (
                f"[SAFETY GATE REJECTED ORIGINAL RECOMMENDATION: {original}]\n"
                f"Reason Code: {code}\n"
                f"Violations: {'; '.join(result.violations)}{option}"
            )
        else:
            recommendation.safety_gate_passed = True
            recommendation.safety_violations = []

        if result.requires_override:
            recommendation.requires_oncologist_override = True
            recommendation.override_reason = result.override_reason
            if result.passed:
                recommendation.recommendation = (recommendation.recommendation or "") + " (requires oncologist sign-off)"

        return recommendation
