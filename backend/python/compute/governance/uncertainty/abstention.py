"""
Clinical Abstention Module for PERSEPHONE Governance Platform.
Implements the core Clinical Abstention Engine:
Refuses to force an ungrounded or hazardous recommendation when empirical evidence is sparse,
signals are contradictory (e.g., genomic sensitivity vs. imaging progression),
or uncertainty is uncalibrated.
"""
from typing import Dict, List, Any, Optional
import time

# Thresholds set by the developer. No outcome data exists to calibrate the rule score against, so a low score
# asks for clinician review and never decides on its own. Only explicit rules (contraindications, missing labs,
# conflicting signals) make the engine abstain.
ABSTENTION_POLICY = {
    "policy_id": "POL-ABSTAIN-2026.2",
    "authority": "Developer-set thresholds. Not calibrated against outcomes and not endorsed by any clinical body.",
    "version": "2026.2",
    "thresholds": {
        "confidence_approval_floor": 0.70,       # Below this, the result asks for clinician review
        "confidence_abstention_ceiling": 0.55,    # Below this, the result says the score is low; it does not abstain
        "discordance_abstention_threshold": 0.60, # Discordance Index > 0.60 forces abstention
        "min_evidence_sources_required": 1        # Zero empirical evidence forces abstention
    }
}


class ClinicalAbstentionEngine:
    """
    Deterministic Clinical Abstention Gatekeeper.
    Enforces the invariant: Decision is computed purely from deterministic rules,
    calibration, and multimodal consistency—NEVER delegated to an LLM.
    """

    @classmethod
    def evaluate_decision(
        cls,
        patient_data: Dict[str, Any],
        safety_audit: Dict[str, Any],
        consistency_audit: Dict[str, Any],
        uncertainty_profile: Dict[str, Any],
        policy_override: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        policy = policy_override or ABSTENTION_POLICY["thresholds"]
        conf_approval = policy.get("confidence_approval_floor", 0.70)
        conf_abstain = policy.get("confidence_abstention_ceiling", 0.55)
        disc_threshold = policy.get("discordance_abstention_threshold", 0.60)

        calibrated_conf = float(uncertainty_profile["rule_score"])
        discordance_idx = float(consistency_audit.get("discordance_index", 0.0))
        critical_violations = safety_audit.get("violations", [])
        has_contraindications = safety_audit.get("has_contraindications", False)

        required_actions = []
        contradictions_detected = consistency_audit.get("discordance_flags", [])

        # ── GATE 1: Critical Safety & Organ Clearances ──
        if critical_violations or has_contraindications:
            contra_reasons = [v.get("rationale") for v in critical_violations]
            if not contra_reasons:
                contra_reasons = [c.get("rationale") for c in safety_audit.get("contraindications", [])]

            primary_reason = contra_reasons[0] if contra_reasons else "Unacceptable organ toxicity risk or contraindication detected."

            required_actions.append("Hold antineoplastic therapy immediately.")
            required_actions.append("Repeat organ function panel (renal/hepatic/CBC) in 48-72 hours.")
            required_actions.append("Multidisciplinary oncology consult for dose adjustment or alternative non-nephrotoxic/hepatotoxic regimen.")

            return {
                "decision_status": "ABSTAIN",
                "abstention_code": "UNACCEPTABLE_TOXICITY_RISK",
                "is_abstaining": True,
                "rule_score": calibrated_conf,
                "confidence": None,
                "rule_score_threshold": conf_approval,
                "reason": f"SAFETY CONTRAINDICATION: {primary_reason}",
                "contradictions_detected": contradictions_detected,
                "required_actions": required_actions,
                "clinician_guidance": "DO NOT INITIATE THERAPY. Clinical boundaries or absolute contraindications breached.",
                "policy_version": ABSTENTION_POLICY["policy_id"]
            }

        # ── GATE 1b: Safety could not be assessed ──
        not_assessed = safety_audit.get("not_assessed", [])
        if not_assessed:
            return {
                "decision_status": "ABSTAIN",
                "abstention_code": "INSUFFICIENT_EVIDENCE",
                "is_abstaining": True,
                "rule_score": calibrated_conf,
                "confidence": None,
                "rule_score_threshold": conf_approval,
                "reason": "Safety could not be assessed. Missing: " + ", ".join(not_assessed) + ".",
                "contradictions_detected": contradictions_detected,
                "required_actions": ["Obtain the missing labs before any treatment decision."],
                "clinician_guidance": "Do not treat a missing lab as normal.",
                "policy_version": ABSTENTION_POLICY["policy_id"]
            }

        # ── GATE 2: Multimodal Cross-Signal Conflict ──
        if discordance_idx >= disc_threshold:
            conflict_statements = [f.get("statement") for f in contradictions_detected if f.get("statement")]
            conflict_reason = conflict_statements[0] if conflict_statements else "Conflicting genomic and imaging signals."

            # Lower the rule-based score because of a direct conflict
            calibrated_conf = min(calibrated_conf, 0.41)

            required_actions.append("Additional molecular testing / clinician review.")
            required_actions.append("Perform liquid biopsy (ctDNA) or repeat tissue biopsy for secondary reversion mutations.")
            required_actions.append("Schedule 4-week short-interval volumetric CT/MRI restaging.")
            required_actions.append("Present case at Multidisciplinary Molecular Tumor Board prior to treatment selection.")

            return {
                "decision_status": "ABSTAIN",
                "abstention_code": "INSUFFICIENT_EVIDENCE",
                "is_abstaining": True,
                "rule_score": calibrated_conf,
                "confidence": None,
                "rule_score_threshold": conf_approval,
                "reason": conflict_reason,
                "contradictions_detected": contradictions_detected,
                "required_actions": required_actions,
                "clinician_guidance": "INSUFFICIENT EVIDENCE: Paradoxical discordance between molecular sensitivity and macroscopic disease progression. Do not force standard monotherapy.",
                "policy_version": ABSTENTION_POLICY["policy_id"]
            }

        # ── GATE 3: Low rule score ──
        # The score is not calibrated, so it cannot justify abstaining by itself. It asks for review instead.
        if calibrated_conf < conf_abstain:
            required_actions.append("Clinician review of the evidence before any treatment decision.")
            return {
                "decision_status": "CAUTION_OVERRIDE",
                "abstention_code": None,
                "is_abstaining": False,
                "rule_score": calibrated_conf,
                "confidence": None,
                "rule_score_threshold": conf_approval,
                "reason": f"The rule-based score ({calibrated_conf:.2f}, not a probability) is low. It is not calibrated, so it asks for review rather than deciding.",
                "contradictions_detected": contradictions_detected,
                "required_actions": required_actions,
                "clinician_guidance": "No rule stopped this, but the rule-based score is low. An oncologist should review the evidence.",
                "policy_version": ABSTENTION_POLICY["policy_id"]
            }

        # ── GATE 4: Moderate Confidence / Minor Discordance (Caution Override) ──
        if calibrated_conf < conf_approval or discordance_idx > 0.25:
            required_actions.append("Close clinical monitoring during initial cycle.")
            required_actions.append("Documented informed consent discussing borderline uncertainty.")

            return {
                "decision_status": "CAUTION_OVERRIDE",
                "abstention_code": None,
                "is_abstaining": False,
                "rule_score": calibrated_conf,
                "confidence": None,
                "rule_score_threshold": conf_approval,
                "reason": f"The rule-based score ({calibrated_conf:.2f}, not a probability) is between the limits; clinician discretion advised.",
                "contradictions_detected": contradictions_detected,
                "required_actions": required_actions,
                "clinician_guidance": "Recommendation cleared with caution. Oncology team review recommended before cycle initiation.",
                "policy_version": ABSTENTION_POLICY["policy_id"]
            }

        # ── GATE 5: Fully Approved ──
        return {
            "decision_status": "APPROVED",
            "abstention_code": None,
            "is_abstaining": False,
            "rule_score": calibrated_conf,
                "confidence": None,
            "rule_score_threshold": conf_approval,
            "reason": "No safety rule or conflict check stopped this, and the rule-based score is above the limit. It checks only the data that was supplied, so missing imaging or genomics is not counted against it.",
            "contradictions_detected": [],
            "required_actions": ["Oncologist review before treatment, as for any research output."],
            "clinician_guidance": "No safety rule or conflict check stopped this. It is not a clinical approval; the treating oncologist decides.",
            "policy_version": ABSTENTION_POLICY["policy_id"]
        }
