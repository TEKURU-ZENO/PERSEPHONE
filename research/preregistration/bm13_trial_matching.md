# Preregistration: BM-13 Clinical Trial Eligibility Validation on Frozen Protocols & Physician Annotations

- **Benchmark ID:** `BM-13-TRIAL-CRITERION-ELIGIBILITY` (Evidence Extension `EXT-BM13-TRIALS`)
- **Baseline Frozen Commit:** `d4630eef42a0e4020cb467bdee094309457156c5`
- **Population Category:** `MOLECULAR_GENOMIC_REFERENCE`
- **Written Before Test Execution:** Yes — locked by SHA-256 prior to running model evaluations on external physician-annotated criterion/trial records.

---

## 1. Separation of Internal Regression Challenge vs External Real-World Validation

1. **Preserved Historical Internal Challenge (`d4630ee`, untouched):**
   - The `48` author-constructed patient–trial pairs (`Precision 1.000`, `Recall 1.000`, `F1 1.000` vs Keyword `F1 0.435`) are preserved strictly as a **deterministic software regression challenge** for parser unit verification. They are **not** used to claim clinical trial-matching superiority.

2. **New Independent Real-Protocol & Genuine Patient Validation Cohorts:**
   - **Cohort 1 — NIH/NCBI Physician-Adjudicated Oncology Criterion & Trial Corpus (`ncbi/TrialGPT-Criterion-Annotations`, Jin et al., *Nature Communications* 2024; Commit `1cfcafde94a1560a33b4addc1638664fe28fc059`):**
     - Genuine de-identified clinical summaries paired with real `ClinicalTrials.gov` (`NCT...`) protocols.
     - **Independent Physician Ground Truth:** Adjudicated by three human clinical experts at NIH/NCBI with **zero involvement of PERSEPHONE's parser** at both:
       1. **Criterion level:** `Included` (`MET`), `Excluded` (`NOT_MET`), and `Not enough information` (`INDETERMINATE`).
       2. **Patient–trial level:** Derived strictly from physician criterion labels (`ELIGIBLE`, `INELIGIBLE` when `>= 1` inclusion is `not met` or `>= 1` exclusion is `met`, and `INDETERMINATE` when `0` violations exist cleanly but `>= 1` required criterion has `not enough information`).
   - **Cohort 2 — Frozen Live `ClinicalTrials.gov` Precision-Oncology Protocol Corpus (`51` `NCT` Protocols) + Genuine De-Identified TCGA Patient Audit (`cdr.tsv` + `mc3.tsv.gz`):**
     - Full protocol records retrieved directly from `ClinicalTrials.gov` REST API v2 (`https://clinicaltrials.gov/api/v2/studies/NCT...`) with retrieval timestamps, raw `eligibilityModule` text, age/sex/status fields, and SHA-256 digests (`research/evidence_extensions/bm13_trials/frozen_protocols.json`).
     - Evaluated against genuine de-identified TCGA cancer patients (`LUAD`, `BRCA`, `OV`, `COAD`, `PRAD`, `SKCM`) carrying real somatic mutations, AJCC stage, and age, where `ECOG` and organ-function laboratory values (`eGFR`, `ANC`, `platelets`, `bilirubin`) are genuinely absent in TCGA — auditing that missing clinical variables produce **`INDETERMINATE`** rather than false **`ELIGIBLE`** calls. Because TCGA pairs lack chart-level physician adjudication, Cohort 2 claims are explicitly restricted to molecular/stage exclusion accuracy and missing-data epistemic safety.

---

## 2. Four Mandatory Comparator Systems

All four systems evaluate the exact same frozen `NCT` protocols and patient records under the three-state clinical decision space (`ELIGIBLE`, `INELIGIBLE`, `INDETERMINATE`):

1. **`Keyword-Lexical-Matcher` (Baseline 1 — Original Keyword Baseline):**
   - Lexical disease/gene/drug token overlap + recruitment check; treats unmentioned clinical labs/ECOG as satisfied.
2. **`Structured-Boolean-Rule-Engine` (Baseline 2 — Explicit Logical Rule Engine):**
   - Deterministic regex + boolean predicate evaluator over age bounds, sex, disease terms, ECOG ceilings, lab cutoffs, prior-treatment keywords, and gene symbols.
3. **`Clinical-Semantic-NLP-Matcher` (Baseline 3 — Pretrained DeBERTa-v3 NLI Semantic Matcher):**
   - Pretrained `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` (`@6f5cf0a2b59c`) clinical entailment scorer mapping `(patient_note, criterion)` into `MET`, `NOT_MET`, or `INDETERMINATE`.
4. **`PERSEPHONE-Eligibility` (System 4 — Integrated Tri-State Molecular + Clinical + Missingness Safety Engine):**
   - Combines canonical HGVS/amino-acid allele resolution (`KRAS G12C` vs `G12D`, `EGFR L858R/Ex19del` vs `Ex20ins`), oncology disease-subtype hierarchy, structured numeric organ-function/ECOG/age inequalities, top-3 sentence evidence retrieval + dual-granularity NLI, and a **hard Tri-State Missingness Safety Gate** that emits `INDETERMINATE` whenever a protocol-required clinical/lab/molecular variable is absent from the patient record.

---

## 3. Preregistered Endpoints & Promotion Rules

1. **Criterion-Level Endpoints (Cohort 1 Physician Criterion Gold Standard):**
   - Macro-averaged 3-class `F1` (`MET`, `NOT_MET`, `INDETERMINATE`), per-class `Precision`, `Recall`, `F1`, False-Inclusion rate (`P(Pred=MET | Truth=NOT_MET)`), False-Exclusion rate (`P(Pred=NOT_MET | Truth=MET)`), and Missing-Data Detection Recall (`P(Pred=INDETERMINATE | Truth=INDETERMINATE)`).
   - Domain stratification: `molecular_biomarker`, `clinical_organ_ecog_stage`, and `prior_therapy_history`.
2. **Patient–Trial-Level Safety & Accuracy Endpoints (Cohort 1 Physician Gold Standard & Cohort 2 TCGA Audit):**
   - **Critical Safety Endpoint:** **False-Positive Eligible Rate (`FPER`) on truly `INELIGIBLE` patient–trial pairs** (`P(Pred=ELIGIBLE | Truth=INELIGIBLE)`), with `1,000`-replicate patient-clustered bootstrap 95% CI (`seed = 20261205`).
   - Tri-state Macro `F1`, `INELIGIBLE` Recall (exclusion sensitivity), `ELIGIBLE` Precision, and `INDETERMINATE` rate.
3. **Decision Rule:**
   - **`SUPERIORITY_DEMONSTRATED`** on physician-adjudicated oncology trial matching requires `PERSEPHONE-Eligibility` to achieve **both**:
     (a) Higher criterion-level Macro `F1` than the strongest external baseline by **$\Delta \ge +0.020$** with 95% patient-clustered bootstrap CI lower bound **`> 0.000`**, **AND**
     (b) Lower or non-inferior patient–trial **False-Positive Eligible Rate (`FPER`)** on `INELIGIBLE` pairs than every baseline (with `0%` silent false-eligible calls when mandatory clinical labs/ECOG are missing in Cohort 2).
   - **`NON_INFERIORITY_DEMONSTRATED`** if 95% CI lower bound of $\Delta\text{Macro-F1}$ is **`> -0.020`** and `FPER` does not exceed the strongest baseline by more than `+0.020`.
   - Otherwise **`BASELINE_RETAINED`** or **`NO_MEANINGFUL_DIFFERENCE`**, with claims explicitly bounded to the demonstrated sub-domains.
