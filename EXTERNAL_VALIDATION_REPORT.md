# PERSEPHONE Consolidated External Validation Report

## 1. Digital Pathology Multi-Hospital & Cross-Scanner Validation (`BM-11`, `EXT-BM11-WSI`)

- **Preregistration:** `research/preregistration/bm11_digital_pathology.md` (`SHA-256: c1e541b0e8c41af33757f5e3a9b30fd432742b4e1d28ea68920f5131755536fb`)
- **Full Detailed Report:** `research/evidence_extensions/bm11_pathology/BM11_EXTERNAL_VALIDATION_REPORT.md`
- **Cohorts Evaluated:**
  1. **Multi-Institution TCGA-BRCA Whole-Slide Diagnostic H&E ROIs (`BCSS`, `0.25 um/px`, `45` unique patients/slides, pathologist 22-class masks):** `24` `DEV_FIT` patients (`12` hospitals), `7` `INTERNAL_PATIENT_TEST` patients, and `14` `EXTERNAL_SITE_TEST` patients from **6 completely unseen hospitals (`E2` Roswell Park, `EW` Univ. Miami, `GM` MD Anderson, `LL` Candler, `OL` Univ. Chicago, `S3` MetroHealth — 0% patient & 0% hospital overlap)**.
  2. **Independent Non-TCGA European Scanner Cohort (`CRC-VAL-HE-7K`, NCT Heidelberg / Mannheim, `0.50 um/px`, `1,436` colorectal H&E patches, `0%` TCGA overlap).**

| Task | `Classical-Haralick-LBP` | `DenseNet121-PathCNN` | `PLIP-ViT-B32` | `PERSEPHONE-WSI-Heuristic` | `PERSEPHONE-Pathology` | Verdict vs Strongest Baseline |
|---|---:|---:|---:|---:|---:|---|
| **Task A:** Internal Patient Tile AUROC | `0.7634` | `0.8258` | `0.8491` | `0.3448` | **`0.8643`** | `NON_INFERIORITY_DEMONSTRATED` ($\Delta=+0.0152$) |
| **Task B:** External Hospital ROI Mean Dice (`HD95 um`) | `0.5814` (`117.8`) | `0.6759` (`66.0`) | `0.6303` (`98.2`) | `0.0000` (`829.4`) | **`0.6541` (`75.1`)** | `NO_MEANINGFUL_DIFFERENCE` ($\Delta=-0.0218$) |
| **Task C1:** Unseen 6 Hospitals Tile AUROC | `0.9037` | `0.9464` | `0.9358` | `0.3107` | **`0.9518`** | `NO_MEANINGFUL_DIFFERENCE` ($\Delta=+0.0053$) |
| **Task C2:** Mannheim Non-TCGA CRC AUROC | `0.7946` | `0.8876` | `0.9384` | `0.4939` | **`0.9571`** | `NON_INFERIORITY_DEMONSTRATED` ($\Delta=+0.0187$) |

---

## 2. Clinical Trial Eligibility External Physician & Frozen Protocol Validation (`BM-13`, `EXT-BM13-TRIALS`)

- **Preregistration:** `research/preregistration/bm13_trial_matching.md` (`SHA-256: d30b6535e630ce90fce13e31a6444d1dc2f436ff5e2294b093b7034c6fad0785`)
- **Full Detailed Report:** `research/evidence_extensions/bm13_trials/BM13_EXTERNAL_VALIDATION_REPORT.md`
- **Independent Physician Gold Standard:** `1,015` three-physician criterion annotations across `105` SIGIR idealised clinical vignettes (`67` oncology criteria across `19` oncology `NCT` protocols; Jin et al., *Nature Communications* 2024; note TrialGPT's full 183-patient evaluation also uses synthetic TREC cohorts), plus `51` frozen live `ClinicalTrials.gov` v2 protocols and `1,152` incomplete TCGA missing-data abstention safety audits (not referral eligibility accuracy).

| System | Locked Holdout (`N=134`) Macro-F1 | All-1,015 OOF Macro-F1 | Missingness Recall (`INDETERMINATE`) | Pair `INELIGIBLE` Recall (`N=105`) | Pair False-Positive Eligible Rate on `INELIGIBLE` | TCGA Incomplete-Record Silent False-Eligible |
|---|---:|---:|---:|---:|---:|---:|
| `Keyword-Lexical-Matcher` | `0.3568` | `0.3067` | `0.0000` | `0.9615` | **`0.0385`** (1/26) | `18/1152` |
| `Structured-Boolean-Rule-Engine` | `0.3969` | `0.4554` | `0.5939` | `0.3846` | **`0.0000`** (0/26) | `N/A` |
| `Clinical-Semantic-NLP-Matcher` | `0.5193` | `0.5440` | `0.4642` | `0.3462` | **`0.1538`** (4/26) | `N/A` |
| `PERSEPHONE-Eligibility` | `0.5421` | `0.5474` | `0.5324` | `0.8846` | **`0.0000`** (0/26) | `0/1152 (0.00%)` |
| `TrialGPT-GPT4-Reference` | `0.2546` | `0.8576` | `0.8703` | `0.9231` | **`0.0000`** (0/26) | `N/A` |

---

## 3. Operational Live ClinicalTrials.gov REST API v2 Connector Validation (Isolated from Frozen BM-13)

- **Full Operational Report:** `research/evidence_extensions/live_trials/LIVE_CONNECTOR_EVALUATION_REPORT.md`
- **API Version & Isolation:** ClinicalTrials.gov REST API v2 `2.0.5` (`dataTimestamp=2026-12-04T10:00:05`), `frozen_bm13_corpus_untouched=True` across `72` freshly synced oncology protocols (`23.76` mean criteria/protocol).
- **Hybrid Retrieval vs Baselines (`Recall@10` / `Condition Precision@10` / `NDCG@10`):** `bm25=0.8827/0.925/0.9278`, `semantic=0.8589/0.975/0.8835`, `hybrid_rrf=0.8566/0.9625/0.897`, **`hybrid_rerank=0.8923/0.9875/0.9346`**.
- **Operational Criterion Safety & Provenance:** Criterion safety Macro-F1 `1.0`; incomplete-record silent false-eligible rate `0/80` (`36` `INDETERMINATE` abstentions); 100% SHA-256 + ClinicalTrials.gov URL + `human_review_required` enforced.

---

## 4. PERSEPHONE MOSAIC v2 (Corrected) & Tahoe-100M Cellular Response Intelligence

- **MOSAIC v2 Corrected Report:** `research/evidence_extensions/mosaic_v2/MOSAIC_V2_CORRECTED_REPORT.md` (Historical v1 preserved untouched at `research/evidence_extensions/mosaic/mosaic_evaluation_results.json`)
- **Fixed-Landmark `OAK` (`Study_4`) Early-Kinetics Ablation (`N=674`, `15` early dropouts disclosed):** Clinical Baseline `AUROC=0.487` (`Brier=0.1623`) -> Early Kinetics Specialist `AUROC=0.86` -> Kinetics + Nested CATE `AUROC=0.8586` -> **Config 4 (`+ Mechanistic`, calibration improvement only) `AUROC=0.8597` (`Brier=0.0975`, `ECE=0.0273`)**; `Delta AUROC (4 vs 3) = +0.0011` (`CI95 [-0.0007, 0.0037]`).
- **Target-Trial `AIPW` (`Study_4` Verified Arms Only: `Arm_1` Docetaxel `N=324` vs `Arm_2` Atezolizumab `N=376`):** Baseline-only ITT `ATE=-0.04643` (95% CI `[-0.10811, 0.01526]`), `E-value=1.775`, Manski censoring bounds `[-0.04935, -0.04627]`.
- **Bayesian Twin & Retained Baselines:** Strict `PatientSpecificCalibrated ==> Identifiable` invariant (`External Shaw identifiable=66.7%`) + split-conformal coverage (`PI80=84.8%/91.2%`, `PI95=98.9%/99.3%`), with `LVCF` retained on longitudinal PSA/CT forecasting and `DenseNet121` (`0.6759` vs `0.6541` Dice) retained on external hospital segmentation.
- **Tahoe-100M Cellular Response Benchmark (`EXPERIMENTAL_CANCER_MODEL`, `clinical_translation_allowed=False`, inside-fold `>=85%` panels ~`15084` genes, zero `nan_to_num`):** Report at `research/evidence_extensions/cellular_benchmark/CELLULAR_RESPONSE_BENCHMARK_REPORT.md`.
  - *Unseen MoA (`A549`, `22` mechanisms, structure-only features):* `Zo1SingleCellOperator` `Pearson=0.3978` (`Systema=0.2812`) vs `Ridge-ChemMoA` `0.3399` (`Systema=0.1613`; MoA-clustered `Systema diff=+0.1195`, `CI95 [0.0958, 0.1382]`).
  - *Untouched Held-Out Cohort (`N=16` conditions, Dev=`339`):* `Ridge` `Pearson=0.3216` / `Zo1` `0.3161` (`Systema=0.1103`) / `Frozen-Dev-Router-2Way` `0.3239` (`diff vs Zo1=+0.0078`, `CI95 [0.0008, 0.0138]`) vs `Official google/cellgemma-e4b (POTENTIALLY_TRAINING_EXPOSED_IN_TAHOE_100M)` `0.0819` (`Zo1 vs CellGemma` `mean_diff=+0.2342`, `CI95 [0.1961, 0.2661]`).

---

## 5. Summary of External Validation Across Remaining Benchmarks

- **`BM-03` (Early RECIST ORR):** Externally validated on unseen Phase III `OAK` (`N=493`, AUROC `0.8468` vs `0.5205`) and `IMvigor210` (`N=93`, AUROC `0.8712`).
- **`BM-01` & `BM-02` (Longitudinal PSA & CT Forecasting):** Externally validated on Winnipeg `Shaw` (`N=15`) and Phase III `Study_4`/`Study_5` (`N=361`/`73`); negative inter-center / parametric findings preserved (`BASELINE_RETAINED`).
- **`BM-05` & `BM-08` (Preclinical PDXE & GDSC2):** Validated on `99` unseen PDX models (`-0.1223` RMSE, `84/99` wins) and `30%` held-out `COSMIC_ID` cell lines across `24` drugs (`+0.3449` Spearman gain), strictly bounded to `EXPERIMENTAL_CANCER_MODEL`.
- **`BM-11` Legacy Transcriptomic Component (`PCAWG`):** Repaired reporting extraction confirming `+0.2361` balanced call rate gain (`RECA-EU 0.9722`, `LIRI-JP 0.9537`), reclassified strictly under molecular bulk RNA-seq generalisation.
- **`BM-12` (Evidence Safety Gate):** Validated on non-overlapping `v6` (`N=40`, `0.0%` vs `20.0%` unsafe) and held-out `CGI v5` (`N=51`, `2.0%` vs `39.2%` unsafe for standalone `gpt-oss:20b`).

