"""
Eligibility Extractor module for PERSEPHONE Clinical Trials Intelligence.
Extracts structured eligibility parameters (biomarkers, stages, ECOG, exclusions)
from clinical trial protocols and evaluates patient matching.
"""
import re

class EligibilityExtractor:
    """
    Parses and extracts structured clinical trial inclusion/exclusion criteria.
    """
    TARGET_GENES = [
        "BRCA1", "BRCA2", "EGFR", "KRAS", "BRAF", "PIK3CA",
        "ALK", "TP53", "ATM", "CHEK2", "PALB2", "RAD51", "RAD51C", "RAD51D", "MET", "HER2", "RET"
    ]

    TARGET_MUTATIONS = [
        "L858R", "T790M", "C797S", "G12D", "G12C", "G12V",
        "V600E", "H1047R", "E545K", "G1202R", "Exon 19 del", "Amplification"
    ]

    BIOMARKERS = [
        "HRD", "MSI-H", "MSS", "dMMR", "pMMR", "TMB-H", "PD-L1"
    ]

    STAGES = [
        "Stage I", "Stage II", "Stage III", "Stage IV",
        "Metastatic", "Advanced", "Recurrent", "Unresectable"
    ]

    COMMON_EXCLUSIONS = [
        ("brain metastases", "untreated or active central nervous system / brain metastases"),
        ("autoimmune", "active severe autoimmune disease requiring systemic immunosuppression"),
        ("resistance", "documented resistance or refractory disease to primary drug class"),
        ("organ dysfunction", "severe hepatic, renal or bone marrow impairment"),
        ("prior parp", "prior treatment with PARP inhibitors in recurrence setting"),
        ("prior immunotherapy", "prior anti-PD-1 / PD-L1 immune checkpoint blockade")
    ]

    AA_3_TO_1 = {
        'ALA': 'A', 'ARG': 'R', 'ASN': 'N', 'ASP': 'D', 'CYS': 'C',
        'GLN': 'Q', 'GLU': 'E', 'GLY': 'G', 'HIS': 'H', 'ILE': 'I',
        'LEU': 'L', 'LYS': 'K', 'MET': 'M', 'PHE': 'F', 'PRO': 'P',
        'SER': 'S', 'THR': 'T', 'TRP': 'W', 'TYR': 'Y', 'VAL': 'V'
    }

    @classmethod
    def normalize_protein_change(cls, notation):
        """
        Normalizes protein amino acid changes to standard short form:
        e.g. 'p.Gly12Asp' -> 'G12D', 'p.Leu858Arg' -> 'L858R', 'p.Arg273His' -> 'R273H'
        """
        if not notation:
            return ""
        s = str(notation).strip()
        # 3-letter amino acid code: p.Gly12Asp or Gly12Asp
        m_3aa = re.match(r'^(?:p\.)?([A-Za-z]{3})(\d+)([A-Za-z]{3})$', s)
        if m_3aa:
            a1 = cls.AA_3_TO_1.get(m_3aa.group(1).upper())
            pos = m_3aa.group(2)
            a2 = cls.AA_3_TO_1.get(m_3aa.group(3).upper())
            if a1 and a2:
                return f"{a1}{pos}{a2}"
        # 1-letter amino acid code: p.G12D or G12D
        m_1aa = re.match(r'^(?:p\.)?([A-Za-z])(\d+)([A-Za-z])$', s)
        if m_1aa:
            return f"{m_1aa.group(1).upper()}{m_1aa.group(2)}{m_1aa.group(3).upper()}"
        # Amplifications
        if "amp" in s.lower():
            return "Amplification"
        # Exon 19 deletions
        if "19" in s and ("del" in s.lower() or "deletion" in s.lower()):
            return "Exon 19 del"
        if s.startswith("p."):
            return s[2:]
        return s

    @classmethod
    def extract_criteria(cls, text, trial=None):
        """
        Parses text and trial metadata to produce structured criteria.
        """
        text_upper = (text or "").upper()
        trial_biomarkers = [b.upper() for b in (trial.get("biomarkers", []) if trial else [])]

        # Cancer types
        cancer_types = [c.lower() for c in (trial.get("cancer_types", []) if trial else [])]
        recruitment_status = (trial.get("recruitment_status") or trial.get("status", "Active")) if trial else "Active"
        required_prior_therapies = [t.lower() for t in (trial.get("required_prior_therapies", []) if trial else [])]
        excluded_prior_therapies = [t.lower() for t in (trial.get("excluded_prior_therapies", []) if trial else [])]

        # Extract required genes (distinguishing case-sensitive EGFR receptor gene from renal eGFR)
        text_for_genes = re.sub(r"\beGFR\b|\bEGFR\b(?=\s*(?:>=|=>|<=|<|>)\s*\d|\s*(?:mL|ml)/min)", " RENAL_GFR ", text or "")
        text_genes_upper = text_for_genes.upper()
        trial_req_biomarkers = [b.upper() for b in (trial.get("required_biomarkers", []) if trial else [])]
        required_genes = set(trial_req_biomarkers or trial_biomarkers)
        for g in cls.TARGET_GENES:
            if re.search(rf"\b{re.escape(g)}\b", text_genes_upper) or g in trial_biomarkers:
                required_genes.add(g)

        # Extract specific mutations
        trial_mutations = trial.get("required_mutations", []) if trial else []
        required_mutations = list(trial_mutations)
        if not required_mutations:
            for m in cls.TARGET_MUTATIONS:
                if m.upper() in text_upper:
                    required_mutations.append(m)

        # Extract general biomarkers (HRD, MSI-H, etc.)
        required_biomarkers = list(trial_req_biomarkers) if trial_req_biomarkers else []
        for b in cls.BIOMARKERS:
            if (b in text_upper or b in trial_biomarkers) and b not in required_biomarkers:
                required_biomarkers.append(b)

        # Extract stages
        stages = []
        trial_stages = trial.get("stage", []) if trial else []
        for s in cls.STAGES:
            if s.upper() in text_upper or s in trial_stages:
                stages.append(s)
        if not stages:
            stages = trial_stages or ["Stage III", "Stage IV"]

        # Parse ECOG status
        ecog_limit = 2
        ecog_range = re.search(r"ECOG\s*(?:PERFORMANCE\s*STATUS\s*)?[0-2]\s*[-–]\s*([0-2])", text_upper)
        if ecog_range:
            try:
                ecog_limit = int(ecog_range.group(1))
            except ValueError:
                pass
        else:
            ecog_match = re.search(r"ECOG\s*(?:PERFORMANCE\s*STATUS\s*)?(?:<=|=<|<)?\s*([0-2])", text_upper)
            if ecog_match:
                try:
                    ecog_limit = int(ecog_match.group(1))
                except ValueError:
                    pass

        # Parse minimum age
        min_age = 18
        age_match = re.search(r"AGE\s*(?:>=|=>|>)?\s*([0-9]{1,2})", text_upper)
        if age_match:
            try:
                min_age = int(age_match.group(1))
            except ValueError:
                pass

        # Identify explicit exclusions
        exclusions = []
        for key, description in cls.COMMON_EXCLUSIONS:
            if key.upper() in text_upper:
                exclusions.append({"key": key, "description": description})

        cohort_dependent_prior_therapies = [t.lower() for t in (trial.get("cohort_dependent_prior_therapies", []) if trial else [])]
        cohort_notes = {k.lower(): v for k, v in (trial.get("cohort_notes", {}) if trial else {}).items()}

        return {
            "required_genes": sorted(list(required_genes)),
            "required_mutations": required_mutations,
            "required_biomarkers": sorted(required_biomarkers),
            "cancer_types": cancer_types,
            "recruitment_status": recruitment_status,
            "required_prior_therapies": required_prior_therapies,
            "cohort_dependent_prior_therapies": cohort_dependent_prior_therapies,
            "cohort_notes": cohort_notes,
            "stages": stages,
            "min_age": min_age,
            "max_ecog": ecog_limit,
            "exclusions": exclusions,
            "excluded_prior_therapies": excluded_prior_therapies
        }

    @classmethod
    def evaluate_eligibility(cls, patient, criteria):
        """
        Evaluates a patient's clinical profile against trial criteria.
        Returns matched criteria, missing requirements, violations, biomarker_match flag,
        and honest status label ('eligible', 'possibly eligible', 'biomarker match, not enrolling').
        """
        # Parse patient variants
        raw_variants = patient.get("variants") or []
        patient_genes = set()
        patient_mutations = set()
        gene_to_mutations = {}

        for item in raw_variants:
            if isinstance(item, dict):
                g = item.get("gene", "").upper()
                alt_raw = item.get("alteration") or item.get("effect") or item.get("variant") or ""
                norm_alt = cls.normalize_protein_change(alt_raw)
                if g:
                    patient_genes.add(g)
                if norm_alt:
                    patient_mutations.add(norm_alt)
                    if g:
                        gene_to_mutations.setdefault(g, set()).add(norm_alt)
            elif isinstance(item, str):
                parts = item.strip().split()
                if len(parts) >= 2:
                    g = parts[0].upper()
                    norm_alt = cls.normalize_protein_change(parts[1])
                    patient_genes.add(g)
                    patient_mutations.add(norm_alt)
                    gene_to_mutations.setdefault(g, set()).add(norm_alt)
                else:
                    g = item.upper()
                    patient_genes.add(g)
                    norm_alt = cls.normalize_protein_change(item)
                    if norm_alt:
                        patient_mutations.add(norm_alt)
                        gene_to_mutations.setdefault(g, set()).add(norm_alt)

        p_stage = patient.get("stage") or ""
        p_age = patient.get("age")
        p_ecog = patient.get("ecog")
        p_prior = [str(t).lower() for t in (patient.get("prior_therapies") or [])]
        p_prior_therapies = p_prior

        # Resolve patient cancer type
        p_cancer_type = (patient.get("cancer_type") or patient.get("cancerType") or "").lower()
        p_diag = (patient.get("diagnosis") or "").lower()
        if not p_cancer_type:
            if "ovarian" in p_diag:
                p_cancer_type = "ovarian"
            elif "lung" in p_diag or "nsclc" in p_diag:
                p_cancer_type = "nsclc"
            elif "colorectal" in p_diag or "colon" in p_diag or "rectal" in p_diag:
                p_cancer_type = "colorectal"
            elif "prostate" in p_diag:
                p_cancer_type = "prostate"
            elif "breast" in p_diag:
                p_cancer_type = "breast"
            else:
                p_cancer_type = p_diag

        matched = []
        missing = []
        violations = []

        # 1. Cancer lineage / Indication check
        t_cancer_types = criteria.get("cancer_types", [])
        cancer_type_ok = False
        if not t_cancer_types:
            cancer_type_ok = True
        elif "solid_tumor" in t_cancer_types:
            cancer_type_ok = True  # Solid tumor basket study
        elif p_cancer_type in t_cancer_types:
            cancer_type_ok = True

        if not cancer_type_ok:
            violations.append(f"Cancer type mismatch: Trial is for {', '.join(t_cancer_types)}, patient has {p_cancer_type or p_diag}")

        # 2. Gene requirement check
        req_genes = criteria.get("required_genes", [])
        gene_hit = patient_genes.intersection(set(req_genes))
        if gene_hit:
            matched.append(f"Genomic variant match: {', '.join(sorted(gene_hit))}")
        elif req_genes:
            missing.append(f"Target genes required: {', '.join(sorted(req_genes))}")

        # 3. Mutation requirement check (e.g. KRAS G12C vs G12D)
        req_mutations = criteria.get("required_mutations", [])
        mutation_ok = True
        if req_mutations:
            has_mut = any(m in patient_mutations for m in req_mutations)
            if has_mut:
                matched_muts = [m for m in req_mutations if m in patient_mutations]
                matched.append(f"Specific mutation verified: {', '.join(matched_muts)}")
            else:
                mutation_ok = False
                p_muts_str = ', '.join(sorted(patient_mutations)) if patient_mutations else 'none'
                req_muts_str = ', '.join(req_mutations)
                if "KRAS" in req_genes and "G12D" in patient_mutations:
                    violations.append(f"Mutation mismatch: Trial requires KRAS {req_muts_str}, patient has KRAS G12D")
                elif "KRAS" in req_genes:
                    violations.append(f"Mutation mismatch: Trial requires KRAS {req_muts_str}, patient has {p_muts_str}")
                else:
                    violations.append(f"Mutation mismatch: Trial requires {req_muts_str}, patient has {p_muts_str}")

        # 4. Biomarker requirement check (HRD, MSI-H/dMMR)
        p_msi = (patient.get("microsatellite_status") or patient.get("msi_status") or "").upper()
        req_biomarkers = criteria.get("required_biomarkers", [])
        for bm in req_biomarkers:
            if bm.upper() in ("MSI-H", "DMMR"):
                if p_msi in ("MSS", "PMMR"):
                    violations.append(f"Biomarker mismatch: Trial requires MSI-H/dMMR, patient has {p_msi}")
                elif p_msi in ("MSI-H", "DMMR"):
                    matched.append(f"Microsatellite status verified ({p_msi})")
            elif bm.upper() == "HRD":
                if "BRCA1" in patient_genes or "BRCA2" in patient_genes:
                    matched.append("HRD deficiency matched via BRCA pathway disruption")

        # 5. Prior therapies audit
        req_prior = criteria.get("required_prior_therapies", [])
        cohort_reqs = [cr.lower() for cr in criteria.get("cohort_dependent_prior_therapies", [])]
        cohort_notes = criteria.get("cohort_notes", {})
        prior_therapy_missing = False
        cohort_missing = False

        for rp in req_prior:
            rp_lower = rp.lower()
            is_satisfied = False
            if "platinum" in rp_lower:
                is_satisfied = any("platinum" in pt or "carbo" in pt or "cisplatin" in pt or "oxaliplatin" in pt for pt in p_prior)
            elif "osimertinib" in rp_lower:
                is_satisfied = any("osimertinib" in pt or "tagrisso" in pt for pt in p_prior)
            else:
                is_satisfied = any(rp_lower in pt or pt in rp_lower for pt in p_prior)

            if is_satisfied:
                matched.append(f"Prior therapy confirmed: {rp}")
            else:
                is_cohort_dep = any(cr in rp_lower or rp_lower in cr for cr in cohort_reqs)
                if is_cohort_dep:
                    cohort_missing = True
                    note = cohort_notes.get(rp) or cohort_notes.get(rp_lower) or f"Cohort requirement: requires prior {rp}"
                    missing.append(note)
                else:
                    prior_therapy_missing = True
                    missing.append(f"Prior therapy requirement not met: Requires prior {rp}")

        # 6. Stage check
        t_stages = criteria.get("stages", [])
        stage_ok = True
        if p_stage and any(p_stage.lower() in s.lower() or s.lower() in p_stage.lower() for s in t_stages):
            matched.append(f"Disease stage compatible: {p_stage}")
        elif t_stages:
            stage_ok = False
            missing.append(f"Stage required: {', '.join(t_stages)}")

        # 7. ECOG check
        if p_ecog is not None:
            if p_ecog <= criteria.get("max_ecog", 2):
                matched.append(f"ECOG status satisfied ({p_ecog} <= {criteria.get('max_ecog', 2)})")
            else:
                violations.append(f"ECOG score {p_ecog} exceeds trial ceiling {criteria.get('max_ecog')}")

        # 8. Age check
        if p_age is not None:
            if p_age >= criteria.get("min_age", 18):
                matched.append(f"Age criterion met ({p_age} >= {criteria.get('min_age')})")
            else:
                violations.append(f"Age {p_age} below minimum age {criteria.get('min_age')}")

        # 9. Laboratory organ-function eligibility audit when labs are supplied
        labs = patient.get("labs") or patient.get("organ_function") or {}
        if labs:
            egfr = labs.get("eGFR")
            anc = labs.get("ANC")
            plt_ct = labs.get("platelets")
            bili = labs.get("bilirubin_xULN")
            if egfr is not None and float(egfr) < float(criteria.get("min_egfr", 30.0)):
                violations.append(f"Laboratory exclusion: eGFR {egfr} mL/min below protocol threshold {criteria.get('min_egfr', 30.0)}")
            elif egfr is not None:
                matched.append(f"Renal function eligible (eGFR {egfr} mL/min)")
            if anc is not None and float(anc) < float(criteria.get("min_anc", 1000.0)):
                violations.append(f"Laboratory exclusion: ANC {anc} cells/uL below protocol minimum {criteria.get('min_anc', 1000.0)}")
            if plt_ct is not None and float(plt_ct) < float(criteria.get("min_platelets", 75000.0)):
                violations.append(f"Laboratory exclusion: Platelets {plt_ct} /uL below protocol minimum {criteria.get('min_platelets', 75000.0)}")
            if bili is not None and float(bili) > float(criteria.get("max_bilirubin_xuln", 2.0)):
                violations.append(f"Laboratory exclusion: Bilirubin {bili}x ULN exceeds protocol limit {criteria.get('max_bilirubin_xuln', 2.0)}x")

        # 10. Exclusion audit
        for excl in criteria.get("exclusions", []):
            k = excl["key"]
            if k == "brain metastases" and patient.get("has_active_cns_metastases", False):
                violations.append("Exclusion: Active central nervous system metastases")
            if k == "autoimmune" and patient.get("has_autoimmune_disease", False):
                violations.append("Exclusion: Active autoimmune disorder")
            if k == "prior parp" and "Olaparib" in (patient.get("prior_therapies") or []) and patient.get("is_parp_resistant", False):
                violations.append("Exclusion: Documented acquired resistance to PARP inhibition")

        # 10. Excluded prior therapies audit
        for ep in criteria.get("excluded_prior_therapies", []):
            if any(ep in pt or pt in ep for pt in p_prior):
                violations.append(f"Exclusion: Prior therapy conflict ({ep.upper()} not permitted; trial requires treatment-naive)")

        # Synthesize biomarker match and enrollment eligibility
        biomarker_violations = [v for v in violations if "Cancer type mismatch" in v or "Mutation mismatch" in v or "Biomarker mismatch" in v]
        biomarker_match = (
            cancer_type_ok and
            (len(gene_hit) > 0 or not req_genes) and
            mutation_ok and
            len(biomarker_violations) == 0
        )

        hard_unmet = (
            not biomarker_match or
            len(violations) > 0 or
            prior_therapy_missing or
            not stage_ok or
            bool(req_genes and not gene_hit)
        )

        if hard_unmet:
            eligibility = "ineligible"
        elif cohort_missing:
            eligibility = "possibly eligible"
        else:
            eligibility = "eligible"

        rec_status = criteria.get("recruitment_status", "Active")
        rec_status_lower = rec_status.lower()
        if "recruiting" in rec_status_lower and not any(x in rec_status_lower for x in ("not recruiting", "completed", "closed", "terminated")):
            enrollment = "recruiting"
        else:
            enrollment = "not enrolling"

        is_eligible = (eligibility == "eligible" and enrollment == "recruiting")

        if eligibility == "ineligible":
            status_label = "ineligible"
        elif enrollment == "not enrolling":
            if eligibility == "possibly eligible":
                status_label = "possibly eligible · not enrolling"
            else:
                status_label = "biomarker match, not enrolling"
        elif eligibility == "possibly eligible":
            status_label = "possibly eligible"
        else:
            status_label = "eligible"

        criterion_evaluations = [
            {
                "domain": "disease_lineage",
                "verdict": "MET" if cancer_type_ok else "NOT_MET",
                "detail": f"Trial lineage {t_cancer_types or ['any']} vs patient '{p_cancer_type or p_diag or 'unspecified'}'",
            },
            {
                "domain": "molecular_gene",
                "verdict": "MET" if (gene_hit or not req_genes) else ("UNKNOWN_MISSING_DATA" if not raw_variants else "NOT_MET"),
                "detail": f"Required genes {req_genes} vs patient {sorted(patient_genes)}",
            },
            {
                "domain": "molecular_alteration",
                "verdict": "MET" if mutation_ok else "NOT_MET",
                "detail": f"Required alterations {req_mutations or ['any']} vs patient {sorted(patient_mutations)}",
            },
            {
                "domain": "stage",
                "verdict": "MET" if stage_ok else ("UNKNOWN_MISSING_DATA" if not p_stage else "NOT_MET"),
                "detail": f"Trial stages {t_stages} vs patient '{p_stage or 'unspecified'}'",
            },
            {
                "domain": "recruitment",
                "verdict": "MET" if enrollment == "recruiting" else "NOT_MET",
                "detail": f"Registry recruitment status: {rec_status}",
            },
        ]

        return {
            "is_eligible": is_eligible,
            "biomarker_match": biomarker_match,
            "eligibility": eligibility,
            "enrollment": enrollment,
            "status_label": status_label,
            "recruitment_status": rec_status,
            "matched_criteria": matched,
            "unmatched_criteria": missing,
            "violations": violations,
            "criterion_evaluations": criterion_evaluations,
        }

    @classmethod
    def evaluate_eligibility_tri_state(cls, patient, criteria, protocol_text=""):
        """
        Strict Clinical-Validation Tri-State Eligibility Evaluator (`ELIGIBLE`, `INELIGIBLE`, `INDETERMINATE`).
        Never silently assumes unmeasured clinical variables (ECOG, organ-function labs, stage,
        prior therapy lines, or somatic molecular profiling) are satisfied.
        """
        base = cls.evaluate_eligibility(patient, criteria)
        violations = list(base.get("violations", []))
        missing_required = []
        txt_up = (protocol_text or "").upper()

        # 1. Explicit violations or non-recruiting status -> INELIGIBLE for active enrollment
        if violations:
            return {
                "tri_state_verdict": "INELIGIBLE",
                "reason_category": "CRITERION_VIOLATED",
                "violations": violations,
                "unmeasured_requirements": [],
                "base_evaluation": base,
            }

        # 2. Required somatic genes / alterations when patient lacks somatic profiling
        req_genes = criteria.get("required_genes", [])
        raw_variants = patient.get("variants")
        if req_genes and not raw_variants:
            missing_required.append(f"Unmeasured somatic variant profile (protocol requires {req_genes})")
        elif req_genes and base["unmatched_criteria"]:
            # Patient HAS variant profiling and lacks the required gene -> INELIGIBLE
            gene_unmet = [u for u in base["unmatched_criteria"] if u.startswith("Target genes required:")]
            if gene_unmet:
                return {
                    "tri_state_verdict": "INELIGIBLE",
                    "reason_category": "MOLECULAR_BIOMARKER_ABSENT",
                    "violations": gene_unmet,
                    "unmeasured_requirements": [],
                    "base_evaluation": base,
                }

        # 3. Disease stage check: missing stage -> INDETERMINATE; incompatible observed stage -> INELIGIBLE
        t_stages = criteria.get("stages", [])
        p_stage = (patient.get("stage") or "").strip()
        if t_stages:
            if not p_stage or p_stage.lower() in ("unspecified", "unknown", "not available", "[not available]"):
                missing_required.append(f"Unmeasured AJCC/FIGO clinical stage (protocol requires {t_stages})")
            elif not any(p_stage.lower() in s.lower() or s.lower() in p_stage.lower() for s in t_stages):
                return {
                    "tri_state_verdict": "INELIGIBLE",
                    "reason_category": "STAGE_MISMATCH",
                    "violations": [f"Observed stage '{p_stage}' outside protocol stages {t_stages}"],
                    "unmeasured_requirements": [],
                    "base_evaluation": base,
                }

        # 4. Prior therapy lines: if protocol requires prior therapy and prior_therapies is unrecorded (None) -> INDETERMINATE
        req_prior = criteria.get("required_prior_therapies", [])
        if req_prior or any(k in txt_up for k in ("PRIOR PLATINUM", "PROGRESSED ON", "PRIOR SYSTEMIC", "PREVIOUSLY TREATED")):
            if "prior_therapies" not in patient or patient.get("prior_therapies") is None:
                missing_required.append("Unmeasured prior systemic therapy history")
            elif any("Prior therapy requirement not met" in u for u in base.get("unmatched_criteria", [])):
                return {
                    "tri_state_verdict": "INELIGIBLE",
                    "reason_category": "PRIOR_THERAPY_NOT_MET",
                    "violations": [u for u in base["unmatched_criteria"] if "Prior therapy" in u],
                    "unmeasured_requirements": [],
                    "base_evaluation": base,
                }

        # 5. ECOG performance status check
        ecog_mentioned = ("ECOG" in txt_up or "KARNOFSKY" in txt_up or "PERFORMANCE STATUS" in txt_up or "max_ecog" in criteria)
        if ecog_mentioned and patient.get("ecog") is None:
            missing_required.append(f"Unmeasured ECOG performance status (protocol ceiling <= {criteria.get('max_ecog', 2)})")

        # 6. Organ-function laboratory panel check
        labs = patient.get("labs") or patient.get("organ_function") or {}
        needs_labs = (
            any(k in txt_up for k in ("CREATININE", "EGFR", "BILIRUBIN", "NEUTROPHIL", "ANC", "PLATELET", "HEMOGLOBIN", "ORGAN FUNCTION", "AST", "ALT"))
            or any(k in criteria for k in ("min_egfr", "min_anc", "min_platelets", "max_bilirubin_xuln"))
        )
        if needs_labs:
            for lab_key, label in (
                ("eGFR", "renal eGFR / creatinine clearance"),
                ("ANC", "absolute neutrophil count (ANC)"),
                ("platelets", "platelet count"),
                ("bilirubin_xULN", "total bilirubin"),
            ):
                if labs.get(lab_key) is None:
                    missing_required.append(f"Unmeasured laboratory value: {label}")

        # 7. CNS metastasis imaging check if protocol excludes active brain metastases
        if any(ex.get("key") == "brain metastases" for ex in criteria.get("exclusions", [])) or "BRAIN METASTAS" in txt_up:
            if "has_active_cns_metastases" not in patient or patient.get("has_active_cns_metastases") is None:
                missing_required.append("Unverified CNS / brain metastasis status")

        if missing_required:
            return {
                "tri_state_verdict": "INDETERMINATE",
                "reason_category": "UNMEASURED_CLINICAL_OR_LAB_CRITERIA",
                "violations": [],
                "unmeasured_requirements": missing_required,
                "base_evaluation": base,
            }

        if base.get("enrollment") != "recruiting":
            return {
                "tri_state_verdict": "INELIGIBLE",
                "reason_category": "PROTOCOL_NOT_ACTIVELY_RECRUITING",
                "violations": [f"Trial status '{base.get('recruitment_status')}' is not actively recruiting"],
                "unmeasured_requirements": [],
                "base_evaluation": base,
            }

        return {
            "tri_state_verdict": "ELIGIBLE",
            "reason_category": "ALL_OBSERVED_AND_REQUIRED_CRITERIA_MET",
            "violations": [],
            "unmeasured_requirements": [],
            "base_evaluation": base,
        }
