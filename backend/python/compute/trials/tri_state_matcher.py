"""
PERSEPHONE Clinical Trial Eligibility Validation Suite (BM-13):
Implements the four preregistered clinical trial eligibility systems under the strict
3-outcome epistemic contract (`MET`, `NOT_MET`, `INDETERMINATE` at criterion level;
`ELIGIBLE`, `INELIGIBLE`, `INDETERMINATE` at patient-trial level):

1. `KeywordLexicalMatcher`        — Original lexical/gene/disease token overlap baseline
2. `StructuredBooleanRuleEngine`  — Explicit regex + numeric inequality + allele boolean engine
3. `ClinicalSemanticNLPMatcher`   — Pretrained DeBERTa-v3 NLI (`MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli`)
4. `PersephoneEligibilityEngine`  — Integrated multi-resolution sentence retrieval + dual-granularity NLI
                                    + structured age/sex/allele/lab rule layer + epistemic missingness gate.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler
import torch
try:
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
except ImportError:  # pragma: no cover - optional extra in lightweight CI/Docker containers
    AutoModelForSequenceClassification = None
    AutoTokenizer = None

from backend.python.compute.trials.eligibility_extractor import EligibilityExtractor

ROOT = Path(__file__).resolve().parents[4]
TRIAL_HF_CACHE = ROOT / "data" / "trial_benchmarks" / "model_cache" / "hf"
if TRIAL_HF_CACHE.exists():
    os.environ.setdefault("HF_HOME", str(TRIAL_HF_CACHE))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

NLI_MODEL_ID = "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli"
NLI_REVISION = "6f5cf0a2b59cabb106aca4c287eed12e357e90eb"

TRI_LABELS = ("MET", "NOT_MET", "INDETERMINATE")
LABEL_TO_INT = {k: i for i, k in enumerate(TRI_LABELS)}
INT_TO_LABEL = {i: k for i, k in enumerate(TRI_LABELS)}

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "has", "had", "are", "was", "were",
    "any", "all", "not", "who", "whom", "whose", "must", "may", "can", "will", "prior", "within",
    "patient", "patients", "subject", "subjects", "participant", "participants", "study", "trial",
    "inclusion", "exclusion", "criteria", "criterion", "history", "diagnosis", "diagnosed", "least",
    "more", "than", "less", "equal", "years", "year", "months", "month", "weeks", "week", "days", "day",
}

NEGATION_CUES = re.compile(
    r"\b(no\s+evidence\s+of|no\s+history\s+of|denies|denied|without|negative\s+for|free\s+of|"
    r"absence\s+of|unremarkable\s+for|ruled\s+out|non-smoker|nonsmoker|never\s+smoked)\b",
    re.IGNORECASE,
)

LAB_AND_SPECIAL_TESTS = (
    ("anc_neutrophil", re.compile(r"\b(anc|absolute\s+neutrophil|neutrophils?)\b", re.I)),
    ("platelets", re.compile(r"\b(platelets?|plt|thrombocyt)\b", re.I)),
    ("hemoglobin", re.compile(r"\b(hemoglobin|haemoglobin|hgb|\bhb\b)\b", re.I)),
    ("renal_egfr_cr", re.compile(r"\b(egfr|creatinine|crcl|cockcroft|glomerular\s+filtration)\b", re.I)),
    ("hepatic_bili_ast", re.compile(r"\b(bilirubin|\bast\b|\balt\b|transaminase|alkaline\s+phosphatase|\buln\b)\b", re.I)),
    ("coagulation_inr", re.compile(r"\b(\binr\b|prothrombin|aptt|\bptt\b)\b", re.I)),
    ("cardiac_qtc_lvef", re.compile(r"\b(qtc|qtcf|fridericia|lvef|ejection\s+fraction|echocardiogram|nyha)\b", re.I)),
    ("viral_serology", re.compile(r"\b(\bhiv\b|hepatitis\s+b|hepatitis\s+c|\bhbv\b|\bhcv\b|hbsag)\b", re.I)),
    ("performance_ecog", re.compile(r"\b(ecog|karnofsky|\bkps\b|zubrod|who\s+performance)\b", re.I)),
    ("informed_consent", re.compile(r"\b(informed\s+consent|willing\s+and\s+able|comply\s+with\s+study)\b", re.I)),
    ("contraception_preg", re.compile(r"\b(pregnan|breastfeed|lactat|contracepti|childbearing|wocbp)\b", re.I)),
)


def map_ncbi_expert_to_tristate(criterion_type: str, expert_label: str) -> str:
    ctype = (criterion_type or "").strip().lower()
    elbl = (expert_label or "").strip().lower()
    if elbl == "not enough information":
        return "INDETERMINATE"
    if ctype == "inclusion":
        if elbl in ("included", "not applicable"):
            return "MET"
        if elbl == "not included":
            return "NOT_MET"
    else:
        if elbl in ("not excluded", "not applicable"):
            return "MET"
        if elbl == "excluded":
            return "NOT_MET"
    return "INDETERMINATE"


def classify_criterion_domain(criterion_text: str) -> str:
    txt = (criterion_text or "").lower()
    if re.search(
        r"\b(brca1?|brca2|egfr|kras|braf|pik3ca|alk|ros1|ret|ntrk|erbb2|her2|met|tp53|msi-h|dmmr|mmr|pd-l1|hrd|mutation|biomarker|receptor|positive|negative)\b",
        txt,
    ):
        return "molecular_biomarker"
    if re.search(
        r"\b(prior|previous|chemotherapy|radiotherapy|radiation|immunotherapy|therapy|treated|treatment|regimen|surgery|resection|washout)\b",
        txt,
    ):
        return "prior_therapy_history"
    return "clinical_organ_ecog_stage"


def aggregate_criteria_to_trial_verdict(criterion_verdicts: Sequence[str]) -> str:
    if any(v == "NOT_MET" for v in criterion_verdicts):
        return "INELIGIBLE"
    if any(v == "INDETERMINATE" for v in criterion_verdicts):
        return "INDETERMINATE"
    return "ELIGIBLE"


def parse_patient_demographics_from_note(note: str) -> Dict[str, Any]:
    txt = note or ""
    age: Optional[int] = None
    m_age = re.search(r"\b(\d{1,3})\s*[-–]?\s*(?:year|yr|y/o|yo)s?[-\s]*(?:old)?\b", txt, re.I)
    if not m_age:
        m_age = re.search(r"\bage\s*(?:is|of|:)?\s*(\d{1,3})\b", txt, re.I)
    if m_age:
        val = int(m_age.group(1))
        if 0 <= val <= 115:
            age = val

    sex: Optional[str] = None
    if re.search(r"\b(woman|female|girl|lady|gravida|para|postmenopausal|premenopausal|pregnant|she\s+presents|her\s+)\b", txt, re.I):
        sex = "female"
    elif re.search(r"\b(man|male|boy|gentleman|prostate|he\s+presents|his\s+)\b", txt, re.I):
        sex = "male"

    return {"age": age, "sex": sex}


def evaluate_deterministic_age_sex_applicability(
    note: str, criterion_text: str, criterion_type: str
) -> Tuple[Optional[str], Dict[str, float]]:
    """
    Evaluates deterministic biological sex, reproductive non-applicability, and explicit age inequalities.
    Returns `(hard_verdict_or_None, feature_flags)`.
    """
    demo = parse_patient_demographics_from_note(note)
    p_age = demo["age"]
    p_sex = demo["sex"]
    crit = criterion_text or ""
    crit_low = crit.lower()
    is_excl = (criterion_type or "").lower() == "exclusion"

    flags = {
        "repro_not_applicable": 0.0,
        "sex_mismatch": 0.0,
        "age_met": 0.0,
        "age_violated": 0.0,
        "consent_procedural": 1.0 if re.search(r"\b(informed\s+consent|willing\s+to\s+comply|able\s+to\s+understand)\b", crit_low) else 0.0,
    }

    # 1. Pregnancy / lactation / WOCBP criteria on male patients or postmenopausal (>= 56 y) females
    if re.search(r"\b(pregnan|breast\s*feed|lactat|nursing\s+women|women\s+of\s+childbearing)\b", crit_low):
        if p_sex == "male" or (p_sex == "female" and p_age is not None and p_age >= 56):
            flags["repro_not_applicable"] = 1.0
            return "MET", flags

    # 2. Explicit single-sex restriction ("Female patients only", "Male participants")
    if not is_excl:
        if re.search(r"\b(female\s+(?:patients|subjects|participants)|women\s+only|postmenopausal\s+women)\b", crit_low) and not re.search(r"\bmale\b|\bmen\b", crit_low):
            if p_sex == "male":
                flags["sex_mismatch"] = 1.0
                return "NOT_MET", flags
        if re.search(r"\b(male\s+(?:patients|subjects|participants)|men\s+only|men\s+with)\b", crit_low) and not re.search(r"\bfemale\b|\bwomen\b", crit_low):
            if p_sex == "female":
                flags["sex_mismatch"] = 1.0
                return "NOT_MET", flags

    # 3. Age inequalities when criterion is primarily an age bound
    if p_age is not None and re.search(r"\bage[ds]?\b|\byears?\s+of\s+age\b|\byears?\s+old\b", crit_low):
        m_range = re.search(r"(?:between\s+|age[ds]?\s*)(\d{1,2})\s*(?:and|to|[-–])\s*(\d{2,3})\s*(?:years)?", crit_low)
        m_min = re.search(r"(?:>=|≥|at\s+least|minimum\s+age\s+of|age[ds]?\s*>=?|older\s+than)\s*(\d{1,2})\s*(?:years)?", crit_low)
        if not m_min:
            m_min = re.search(r"(\d{1,2})\s*years?\s+(?:of\s+age\s+)?(?:or\s+older|and\s+older|and\s+above)", crit_low)
        m_max = re.search(r"(?:<=|≤|at\s+most|younger\s+than|under|age[ds]?\s*<=?|<)\s*(\d{1,3})\s*years?", crit_low)

        age_only_clause = len(crit_low.split()) <= 22
        if m_range:
            lo, hi = int(m_range.group(1)), int(m_range.group(2))
            in_rng = lo <= p_age <= hi
            if not is_excl:
                if not in_rng:
                    flags["age_violated"] = 1.0
                    return "NOT_MET", flags
                flags["age_met"] = 1.0
                if age_only_clause:
                    return "MET", flags
            else:
                if in_rng and age_only_clause:
                    flags["age_violated"] = 1.0
                    return "NOT_MET", flags
        elif m_min:
            lo = int(m_min.group(1))
            ok = p_age >= lo
            if not is_excl:
                if not ok:
                    flags["age_violated"] = 1.0
                    return "NOT_MET", flags
                flags["age_met"] = 1.0
                if age_only_clause and not m_max:
                    return "MET", flags
        if m_max and not m_range:
            hi = int(m_max.group(1))
            if not is_excl and p_age > hi:
                flags["age_violated"] = 1.0
                return "NOT_MET", flags
            if is_excl and p_age < hi and "under" in crit_low and age_only_clause:
                flags["age_violated"] = 1.0
                return "NOT_MET", flags

    return None, flags


def extract_content_tokens(text: str) -> set[str]:
    toks = re.findall(r"[a-zA-Z0-9\+\-]{3,}", (text or "").lower())
    return {t for t in toks if t not in STOPWORDS and not t.isdigit()}


def split_clinical_sentences(note: str) -> List[str]:
    raw_lines = [ln.strip() for ln in re.split(r"[\n\r]+|(?<=[\.\?;])\s+", note or "") if ln.strip()]
    cleaned = [re.sub(r"^\d+\.\s*", "", ln).strip() for ln in raw_lines if len(ln.strip()) >= 4]
    return cleaned or [note or ""]


def retrieve_top_k_sentences(note: str, criterion: str, k: int = 3) -> Tuple[str, float, float]:
    sents = split_clinical_sentences(note)
    c_toks = extract_content_tokens(criterion)
    if not sents:
        return "", 0.0, 0.0
    scored: List[Tuple[float, int, str]] = []
    for idx, s in enumerate(sents):
        s_toks = extract_content_tokens(s)
        overlap = len(c_toks & s_toks) / max(1.0, float(len(c_toks)))
        # Character 4-gram Jaccard bonus for clinical morphology (e.g. 'angina'/'anginal', 'metastasis'/'metastatic')
        s_low, c_low = s.lower(), criterion.lower()
        c_ng = {c_low[i : i + 4] for i in range(max(0, len(c_low) - 3))}
        s_ng = {s_low[i : i + 4] for i in range(max(0, len(s_low) - 3))}
        ng_sim = len(c_ng & s_ng) / max(1.0, float(len(c_ng)))
        score = 0.65 * overlap + 0.35 * ng_sim
        scored.append((score, idx, s))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = sorted(scored[:k], key=lambda x: x[1])
    max_sim = float(scored[0][0]) if scored else 0.0
    mean_top = float(np.mean([x[0] for x in scored[: min(k, len(scored))]]))
    return " ".join(x[2] for x in top), max_sim, mean_top


class KeywordLexicalMatcher:
    """Baseline 1: Original lexical/keyword overlap matcher (no negation or epistemic missingness gate)."""

    def predict_criterion(self, note: str, criterion_text: str, criterion_type: str) -> str:
        c_toks = extract_content_tokens(criterion_text)
        n_toks = extract_content_tokens(note)
        overlap = len(c_toks & n_toks) / max(1.0, float(len(c_toks)))
        is_excl = (criterion_type or "").lower() == "exclusion"
        if is_excl:
            # Naive lexical exclusion triggers NOT_MET whenever >= 35% of exclusion tokens appear in note (even if negated!)
            return "NOT_MET" if overlap >= 0.35 else "MET"
        else:
            # Naive lexical inclusion assumes MET if moderate overlap, else NOT_MET (never emits INDETERMINATE)
            return "MET" if overlap >= 0.18 else "NOT_MET"


class StructuredBooleanRuleEngine:
    """Baseline 2: Deterministic regex + boolean rule parser (age, sex, allele, NegEx lexical predicates)."""

    def predict_criterion(self, note: str, criterion_text: str, criterion_type: str) -> str:
        hard_v, _ = evaluate_deterministic_age_sex_applicability(note, criterion_text, criterion_type)
        if hard_v is not None:
            return hard_v

        is_excl = (criterion_type or "").lower() == "exclusion"
        # Check somatic allele conflicts when explicit gene+mutation appears
        for gene in EligibilityExtractor.TARGET_GENES:
            if re.search(rf"\b{gene}\b", criterion_text or "", re.I):
                req_muts = [m for m in EligibilityExtractor.TARGET_MUTATIONS if m.lower() in (criterion_text or "").lower()]
                if re.search(rf"\b{gene}\b", note or "", re.I):
                    if req_muts and not any(m.lower() in (note or "").lower() for m in req_muts):
                        return "MET" if is_excl else "NOT_MET"
                    return "NOT_MET" if is_excl else "MET"
                return "INDETERMINATE"

        # Check unmentioned specialized lab/serology panels
        for _, pat in LAB_AND_SPECIAL_TESTS:
            if pat.search(criterion_text or "") and not pat.search(note or ""):
                return "INDETERMINATE"

        top_snip, max_sim, _ = retrieve_top_k_sentences(note, criterion_text, k=2)
        negated_in_note = bool(NEGATION_CUES.search(top_snip))
        if is_excl:
            if max_sim >= 0.32:
                return "MET" if negated_in_note else "NOT_MET"
            return "MET"
        else:
            if max_sim >= 0.25:
                return "NOT_MET" if negated_in_note else "MET"
            return "INDETERMINATE"


class DeBERTaClinicalNLIBackbone:
    """GPU/CPU batched wrapper around `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli`."""

    def __init__(self):
        if AutoTokenizer is None or AutoModelForSequenceClassification is None:
            raise RuntimeError("transformers package is required for DeBERTaClinicalNLIBackbone")
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        snap_dir = TRIAL_HF_CACHE / f"models--{NLI_MODEL_ID.replace('/', '--')}" / "snapshots" / NLI_REVISION
        if snap_dir.is_dir():
            self.tokenizer = AutoTokenizer.from_pretrained(str(snap_dir), local_files_only=True)
            self.model = AutoModelForSequenceClassification.from_pretrained(
                str(snap_dir), local_files_only=True, use_safetensors=True
            ).to(self.device).eval()
        else:
            cache_kw = {"cache_dir": str(TRIAL_HF_CACHE)} if TRIAL_HF_CACHE.exists() else {}
            self.tokenizer = AutoTokenizer.from_pretrained(NLI_MODEL_ID, revision=NLI_REVISION, **cache_kw)
            self.model = AutoModelForSequenceClassification.from_pretrained(
                NLI_MODEL_ID, revision=NLI_REVISION, use_safetensors=True, **cache_kw
            ).to(self.device).eval()

        id2l = {lbl.lower(): idx for idx, lbl in self.model.config.id2label.items()}
        self.idx_entail = id2l["entailment"]
        self.idx_neutral = id2l["neutral"]
        self.idx_contra = id2l["contradiction"]

    @torch.inference_mode()
    def score_pairs(self, pairs: Sequence[Tuple[str, str]], batch_size: int = 32) -> np.ndarray:
        """Returns `(N, 3)` array `[p_entail, p_neutral, p_contradict]`."""
        n = len(pairs)
        out = np.zeros((n, 3), dtype=np.float32)
        for start in range(0, n, batch_size):
            chunk = pairs[start : start + batch_size]
            enc = self.tokenizer(
                [p for p, _ in chunk],
                [h for _, h in chunk],
                return_tensors="pt",
                padding=True,
                truncation="only_first",
                max_length=512,
            ).to(self.device)
            probs = torch.softmax(self.model(**enc).logits.float(), dim=-1).cpu().numpy()
            out[start : start + batch_size, 0] = probs[:, self.idx_entail]
            out[start : start + batch_size, 1] = probs[:, self.idx_neutral]
            out[start : start + batch_size, 2] = probs[:, self.idx_contra]
        return out


class ClinicalSemanticNLPMatcher:
    """
    Baseline 3: Pure Pretrained DeBERTa-v3 NLI Semantic Matcher on `(full_note, criterion_text)`
    with polarity-aware linear calibration fitted strictly on `training == True`.
    """

    def __init__(self, random_state: int = 20261205):
        self.scaler = StandardScaler()
        self.clf = LogisticRegression(C=1.0, max_iter=1000, random_state=random_state)

    @staticmethod
    def build_features(full_nli_probs: np.ndarray, criterion_types: Sequence[str]) -> np.ndarray:
        feats = []
        for (pe, pn, pc), ctype in zip(full_nli_probs, criterion_types):
            is_inc = 1.0 if (ctype or "").lower() == "inclusion" else 0.0
            is_exc = 1.0 - is_inc
            feats.append([is_inc, is_exc, pe * is_inc, pn * is_inc, pc * is_inc, pe * is_exc, pn * is_exc, pc * is_exc])
        return np.asarray(feats, dtype=np.float32)

    def fit(self, full_nli_probs: np.ndarray, criterion_types: Sequence[str], y_int: np.ndarray) -> "ClinicalSemanticNLPMatcher":
        X = self.scaler.fit_transform(self.build_features(full_nli_probs, criterion_types))
        self.clf.fit(X, y_int)
        return self

    def predict_proba(self, full_nli_probs: np.ndarray, criterion_types: Sequence[str]) -> np.ndarray:
        X = self.scaler.transform(self.build_features(full_nli_probs, criterion_types))
        return self.clf.predict_proba(X)

    def predict(self, full_nli_probs: np.ndarray, criterion_types: Sequence[str]) -> List[str]:
        probs = self.predict_proba(full_nli_probs, criterion_types)
        return [INT_TO_LABEL[int(i)] for i in np.argmax(probs, axis=1)]


class PersephoneEligibilityEngine:
    """
    System 4: PERSEPHONE Integrated Tri-State Clinical + Molecular + Epistemic Safety Engine.
    Combines:
    1. Deterministic biological sex, reproductive non-applicability, and explicit age-bound solver.
    2. Top-3 sentence retrieval to prevent multi-paragraph clinical note dilution + dual-granularity DeBERTa-v3 NLI.
    3. Explicit organ-system / serology / ECG / ECOG measurement presence detector (`unmeasured_lab_req`).
    4. Patient-grouped CV regularised multiclass head (`balanced` macro-F1 tuning strictly on `training == True`)
       with a conservative safety threshold against false `MET` calls on `NOT_MET` exclusions.
    """

    def __init__(self, random_state: int = 20261205):
        self.random_state = random_state
        self.scaler = StandardScaler()
        self.clf: Optional[LogisticRegression] = None
        self.class_priors_adj = np.ones(3, dtype=np.float64)

    @staticmethod
    def extract_multimodal_features(
        notes: Sequence[str],
        criteria_texts: Sequence[str],
        criterion_types: Sequence[str],
        full_nli: np.ndarray,
        snip_nli: np.ndarray,
        snip_stats: Sequence[Tuple[str, float, float]],
    ) -> Tuple[np.ndarray, List[Optional[str]]]:
        rows: List[List[float]] = []
        hard_overrides: List[Optional[str]] = []

        for idx, (note, crit, ctype) in enumerate(zip(notes, criteria_texts, criterion_types)):
            hard_v, d_flags = evaluate_deterministic_age_sex_applicability(note, crit, ctype)
            hard_overrides.append(hard_v)

            is_inc = 1.0 if (ctype or "").lower() == "inclusion" else 0.0
            is_exc = 1.0 - is_inc
            pe_f, pn_f, pc_f = [float(x) for x in full_nli[idx]]
            pe_s, pn_s, pc_s = [float(x) for x in snip_nli[idx]]
            top_snip, max_sim, mean_sim = snip_stats[idx]

            unmeasured_test = 0.0
            measured_test = 0.0
            for _, pat in LAB_AND_SPECIAL_TESTS:
                if pat.search(crit or ""):
                    if pat.search(note or ""):
                        measured_test = 1.0
                    else:
                        unmeasured_test = 1.0

            neg_in_snip = 1.0 if NEGATION_CUES.search(top_snip) else 0.0
            neg_in_crit = 1.0 if NEGATION_CUES.search(crit or "") else 0.0
            crit_len_log = float(np.log1p(len((crit or "").split())))
            note_len_log = float(np.log1p(len((note or "").split())))
            has_numeric_cut = 1.0 if re.search(r"(?:>=|<=|>|<|≥|≤|\d+\s*(?:mg|ml|g/dl|mmhg|%|uln|iu))", crit or "", re.I) else 0.0

            rows.append(
                [
                    is_inc,
                    is_exc,
                    # Snippet-focused NLI interacted with inclusion/exclusion polarity
                    pe_s * is_inc,
                    pn_s * is_inc,
                    pc_s * is_inc,
                    pe_s * is_exc,
                    pn_s * is_exc,
                    pc_s * is_exc,
                    # Full-note NLI interacted with inclusion/exclusion polarity
                    pe_f * is_inc,
                    pn_f * is_inc,
                    pc_f * is_inc,
                    pe_f * is_exc,
                    pn_f * is_exc,
                    pc_f * is_exc,
                    # Retrieval & epistemic missingness signals
                    max_sim * is_inc,
                    max_sim * is_exc,
                    mean_sim,
                    unmeasured_test * is_inc,
                    unmeasured_test * is_exc,
                    measured_test,
                    neg_in_snip * is_inc,
                    neg_in_snip * is_exc,
                    neg_in_crit,
                    has_numeric_cut,
                    d_flags["consent_procedural"],
                    d_flags["age_met"],
                    crit_len_log,
                    note_len_log,
                ]
            )
        return np.asarray(rows, dtype=np.float32), hard_overrides

    def fit(
        self,
        X_raw: np.ndarray,
        hard_overrides: Sequence[Optional[str]],
        y_int: np.ndarray,
        patient_groups: Sequence[str],
    ) -> "PersephoneEligibilityEngine":
        Xs = self.scaler.fit_transform(X_raw)
        gkf = GroupKFold(n_splits=min(5, len(set(patient_groups))))

        best_c = 0.5
        best_f1 = -1.0
        best_oof_probs = np.zeros((len(y_int), 3), dtype=np.float64)

        from sklearn.metrics import f1_score

        for c_val in (0.1, 0.3, 0.5, 1.0, 2.0):
            oof_p = np.zeros((len(y_int), 3), dtype=np.float64)
            for tr_i, va_i in gkf.split(Xs, y_int, groups=patient_groups):
                sc_f = StandardScaler().fit(X_raw[tr_i])
                m = LogisticRegression(
                    C=c_val, class_weight="balanced", max_iter=1000, random_state=self.random_state
                )
                m.fit(sc_f.transform(X_raw[tr_i]), y_int[tr_i])
                oof_p[va_i] = m.predict_proba(sc_f.transform(X_raw[va_i]))

            preds = np.argmax(oof_p, axis=1)
            for i, hv in enumerate(hard_overrides):
                if hv is not None:
                    preds[i] = LABEL_TO_INT[hv]
            mf1 = float(f1_score(y_int, preds, average="macro"))
            if mf1 > best_f1:
                best_f1 = mf1
                best_c = c_val
                best_oof_probs = oof_p

        # Tune probability multipliers on OOF strictly inside training==True to balance macro-F1 & safety
        best_mult = np.array([1.0, 1.0, 1.0], dtype=np.float64)
        best_cal_f1 = best_f1
        for m_not_met in (0.85, 1.0, 1.15, 1.30):
            for m_indet in (0.85, 1.0, 1.15):
                mult = np.array([1.0, m_not_met, m_indet])
                adj = best_oof_probs * mult[None, :]
                preds = np.argmax(adj, axis=1)
                for i, hv in enumerate(hard_overrides):
                    if hv is not None:
                        preds[i] = LABEL_TO_INT[hv]
                mf1 = float(f1_score(y_int, preds, average="macro"))
                if mf1 > best_cal_f1:
                    best_cal_f1 = mf1
                    best_mult = mult

        self.class_priors_adj = best_mult
        self.clf = LogisticRegression(
            C=best_c, class_weight="balanced", max_iter=1000, random_state=self.random_state
        )
        self.clf.fit(Xs, y_int)
        return self

    def predict(self, X_raw: np.ndarray, hard_overrides: Sequence[Optional[str]]) -> List[str]:
        assert self.clf is not None
        probs = self.clf.predict_proba(self.scaler.transform(X_raw)) * self.class_priors_adj[None, :]
        pred_idx = np.argmax(probs, axis=1)
        out: List[str] = []
        for idx, hv in enumerate(hard_overrides):
            out.append(hv if hv is not None else INT_TO_LABEL[int(pred_idx[idx])])
        return out
