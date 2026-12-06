# BM-13 External Clinical Trial Eligibility Validation Report

- **Baseline Frozen Commit:** `d4630eef42a0e4020cb467bdee094309457156c5` (untouched)
- **Preregistration:** `research/preregistration/bm13_trial_matching.md` (`SHA-256: d30b6535e630ce90fce13e31a6444d1dc2f436ff5e2294b093b7034c6fad0785`)
- **Frozen `ClinicalTrials.gov` Corpus:** `51` live v2 API protocols (`SHA-256: ecbea240d9af1057d9d8b8b110a95db94ca375104b7acfaf8d6cf0772f7033f7`)
- **Independent Physician Gold Standard:** NIH/NCBI `TrialGPT-Criterion-Annotations` (`1,015` three-physician criterion annotations from `105` SIGIR idealised clinical vignettes across `19` oncology `NCT` protocols; **0% PERSEPHONE involvement**; note Jin et al. 2024's full 183-patient TrialGPT benchmark also includes synthetic TREC cohorts)

## 1. Preserved Internal Regression Challenge vs External Physician Validation

- The original `48` author-constructed patient-trial pairs (`100%` accuracy vs `72.9%` keyword) are preserved strictly as an **internal deterministic software regression check**, not external scientific evidence.

## 2. Cohort 1 — NIH/NCBI Physician-Adjudicated Criterion & Patient-Trial Benchmark

### 2A. Locked Holdout Test Split (`training == False`, `0%` patient overlap, `N=134` criteria)

| System | Criterion Macro-F1 | Accuracy | False Inclusion (`NOT_MET -> MET`) | Missingness Recall (`INDETERMINATE`) | Patient-Trial False-Positive Eligible Rate on `INELIGIBLE` |
|---|---:|---:|---:|---:|---:|
| `Keyword-Lexical-Matcher` | `0.3568` | `0.5896` | `0.0000` | `0.0000` | `0.0000` (0/6) |
| `Structured-Boolean-Rule-Engine` | `0.3969` | `0.6343` | `0.0000` | `0.4390` | `0.0000` (0/6) |
| `Clinical-Semantic-NLP-Matcher` | `0.5193` | `0.7015` | `0.0000` | `0.4146` | `0.0000` (0/6) |
| `PERSEPHONE-Eligibility` | `0.5421` | `0.6493` | `0.0000` | `0.4634` | `0.0000` (0/6) |
| `TrialGPT-GPT4-Reference` | `0.2546` | `0.4030` | `0.3333` | `0.0732` | `0.1667` (1/6) |

- **Locked Holdout Comparison vs Strongest Local Baseline (`Clinical-Semantic-NLP-Matcher`):** $\Delta\text{Macro-F1} = +0.0228$ (95% patient-clustered CI `[-0.1444, 0.195]`) -> **`NO_MEANINGFUL_DIFFERENCE`**

### 2B. Full Out-of-Patient 5-Fold Cross-Validation (`N=1,015` criteria, `105` real patient-trial pairs) & Oncology Subset (`N=67` criteria)

| System | All-1,015 Macro-F1 | All-1,015 Missingness Recall | Pair `INELIGIBLE` Recall (`N=105`) | Pair False-Positive Eligible Rate on `INELIGIBLE` | Oncology (`N=67`) Macro-F1 | Oncology Pair FPER |
|---|---:|---:|---:|---:|---:|---:|
| `Keyword-Lexical-Matcher` | `0.3067` | `0.0000` | `0.9615` | `0.0385` (1/26) | `0.2759` | `0.0000` |
| `Structured-Boolean-Rule-Engine` | `0.4554` | `0.5939` | `0.3846` | `0.0000` (0/26) | `0.4728` | `0.0000` |
| `Clinical-Semantic-NLP-Matcher` | `0.5440` | `0.4642` | `0.3462` | `0.1538` (4/26) | `0.5048` | `0.0000` |
| `PERSEPHONE-Eligibility` | `0.5474` | `0.5324` | `0.8846` | `0.0000` (0/26) | `0.4982` | `0.0000` |
| `TrialGPT-GPT4-Reference` | `0.8576` | `0.8703` | `0.9231` | `0.0000` (0/26) | `0.6225` | `0.0000` |

- **All-1,015 Out-of-Patient Verdict vs `Clinical-Semantic-NLP-Matcher`:** $\Delta\text{Macro-F1} = +0.0035$ (95% CI `[-0.049, 0.0592]`) -> **`NO_MEANINGFUL_DIFFERENCE`**
- **Oncology-67 Physician Subset Verdict vs `Clinical-Semantic-NLP-Matcher`:** $\Delta\text{Macro-F1} = -0.0067$ (95% CI `[-0.113, 0.0529]`) -> **`NO_MEANINGFUL_DIFFERENCE`**

## 3. Cohort 2 — Genuine TCGA Multi-Cancer Patient Audit on 28 Frozen Oncology Protocols (`1,008` Evaluations)

> **Claim Restriction & Provenance Scope:** TCGA patient-protocol pairings lack EHR clinical notes and human physician trial adjudication; results are used strictly to verify deterministic molecular/stage/status exclusions and 0% silent false-Eligible assumptions when ECOG/laboratory panels are unmeasured.

- **Real TCGA Patients (`cdr.tsv` + `mc3.tsv.gz`):** `36` patients (`LUAD, BRCA, OV, COAD, PRAD, SKCM`) × `32` frozen oncology protocols = `1152` pairs.
- **PERSEPHONE Tri-State Verdicts:** `{'ELIGIBLE': 0, 'INELIGIBLE': 758, 'INDETERMINATE': 394}`
- **Silent False-Eligible Rate on Incomplete Records (Missing ECOG/Labs):**
  - `Keyword-Lexical-Matcher`: `18/1152` (`1.56%`)
  - `Legacy-Binary-Extractor-v2.0`: `0/1152` (`0.00%`)
  - `PERSEPHONE-Eligibility-TriState`: **`0/1152` (`0.00%`)**

