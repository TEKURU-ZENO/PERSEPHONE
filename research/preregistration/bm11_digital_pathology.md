# Preregistration: BM-11 Genuine Digital Pathology Image Evaluation

- **Benchmark ID:** `BM-11-PATHOLOGY-CYTO-TISSUE` (Evidence Extension `EXT-BM11-WSI`)
- **Baseline Frozen Commit:** `d4630eef42a0e4020cb467bdee094309457156c5`
- **Population Category:** `RADIOLOGY_PATHOLOGY_COLLECTION`
- **Written Before Test Execution:** Yes — locked by SHA-256 prior to executing model evaluations on held-out hospital slides.

---

## 1. Separation of Historical Components vs New Genuine Image Evidence

1. **Preserved Historical Components (`d4630ee`, untouched):**
   - `UCI WDBC (N=569; locked test N=114)`: Tabular FNA nuclear morphometry only (`AUROC 0.9960`, parity with Logistic Regression — does **not** establish WSI performance).
   - `PCAWG RECA-EU (N=100) & LIRI-JP (N=130)`: Bulk RNA-seq transcriptomic tumour/normal evidence (`+23.6` pts balanced call rate — reclassified as molecular/transcriptomic evidence, **not** histopathology image generalisation).
   - `HPA v25 IHC (25 ERBB2 records)`: Curated normal-tissue IHC reference table only.

2. **New Genuine De-Identified Histopathology Image Cohorts:**
   - **Cohort 1 — Multi-Institution TCGA-BRCA Diagnostic Whole-Slide H&E ROIs + Pixel Masks (`BCSS`, Amgad et al., *Bioinformatics* 2019; `nabil-m/bcss` `@bc7c13d`, License: `CC0 1.0`):**
     - High-resolution (`0.25 µm/px`, `40×` Aperio scanner) FFPE diagnostic H&E slide regions (`TCGA-<TSS>-<Participant>-DX1`) with expert pathologist-verified 22-class pixel-level semantic segmentation masks.
     - One diagnostic slide ROI per unique patient (`TCGA-<TSS>-<Participant>`), joined with TCGA PanCanAtlas Clinical Data Resource (`cdr.tsv`) for histological subtype and AJCC stage.
     - **Institution-Level Split (Amgad et al. 2019 external-hospital protocol):**
       - **Held-Out External Hospitals (`TEST_EXTERNAL_TSS`):** Tissue Source Sites `OL` (Univ. of Chicago), `LL` (Candler), `E2` (Roswell Park), `EW` (Univ. of Miami), `GM` (MD Anderson), `S3` (MetroHealth). **Zero slides or patches from these hospitals appear in training or hyperparameter selection.**
       - **Development Hospitals (`DEV_TSS`):** Remaining TCGA Tissue Source Sites (`A1`, `A2`, `A7`, `A8`, `AC`, `AN`, `AO`, `AQ`, `AR`, `B6`, `BH`, `C8`, `D8`, `GI`, `HN`), partitioned strictly by `patient_id` (`75%` fit / `25%` internal patient holdout).
   - **Cohort 2 — Independent Non-TCGA European Hospital & Scanner Cohort (`CRC-VAL-HE-7K`, Kather et al., *PLOS Medicine* 2019; `nirschl-lab/kather_et_al_2018_val7k` test shard, License: `CC BY 4.0`):**
     - Genuine human colorectal adenocarcinoma FFPE H&E patches (`224 × 224 px`, `0.50 µm/px` `20×` Aperio scanner) from **Pathology Archive Mannheim / NCT Heidelberg, Germany** — **0% overlap with TCGA**, eliminating any TCGA foundation-model pretraining exposure.
     - Pathologist-verified 9-class labels (`TUM` colorectal adenocarcinoma epithelium vs non-tumour tissue classes `STR`, `LYM`, `NORM`, `ADI`, `DEB`, `MUC`, `MUS`; pure `BACK` glass tiles evaluated separately by OOD refusal gate).

---

## 2. Three Preregistered Tasks & Endpoints

### Task A — Patch-Level Tissue / Tumour Classification (Internal Patient Holdout)
- **Unit of analysis:** Non-overlapping `224 × 224` H&E tiles extracted from valid annotated ROI pixels (`mask > 0` and `mask not in {7, 15}`), labeled positive (`y = 1`) when neoplastic epithelium (`mask in {1: invasive_tumor, 19: angioinvasion, 20: dcis}`) comprises `>= 50%` of valid pixels, and negative (`y = 0`, stroma / lymphocytic infiltrate / necrosis / benign duct / adipose) when `< 10%` neoplastic pixels (ambiguous border tiles `10%–50%` excluded from binary tile benchmark but retained in dense pixel segmentation Task B).
- **Primary Metrics:** `AUROC`, `AUPRC`, `Sensitivity`, `Specificity`.

### Task B — Dense Pixel-Level Tumour-Region Segmentation (Held-Out Slides)
- **Unit of analysis:** Full whole-slide ROI spatial grid upsampled to native annotated ROI mask, masked to valid pathologist-annotated pixels `mask not in {0, 7, 15}`.
- **Ground Truth:** Neoplastic tumour region `mask in {1, 19, 20}` vs non-neoplastic microenvironment (`stroma`, `lymphocytes`, `necrosis`, `fat`, `vessels`, `benign_duct`).
- **Primary Metrics:** Per-slide **Sørensen–Dice coefficient (`Dice`)**, **Intersection-over-Union (`IoU`)**, and **95th-percentile Hausdorff Distance (`HD95`, in pixels and microns at `0.25 µm/px`)**.

### Task C — Multi-Site & Cross-Scanner External Generalisation
1. **Unseen TCGA Hospitals (`TEST_EXTERNAL_TSS`, Breast H&E `0.25 µm/px`):** Zero-shot transfer of models fitted only on `DEV_TSS` to `OL, LL, E2, EW, GM, S3` — reporting AUROC, AUPRC, Dice, IoU, HD95, Brier score, Expected Calibration Error (`ECE`, 10 bins), and per-hospital subgroup breakdown.
2. **Cross-Organ & Non-TCGA Scanner Transfer (`CRC-VAL-HE-7K` Mannheim Hospital, Colorectal H&E `0.50 µm/px`):** Cross-institution / cross-cancer transfer of H&E tumour-epithelium detectors trained **only** on `DEV_TSS` breast H&E, testing true cross-scanner generalisation without TCGA pretraining leakage.

---

## 3. Four Mandatory Comparator Models

All four systems receive identical training slides (`DEV_TSS` fit split) and identical held-out test slides/patches:

1. **Classical Image-Feature Classifier (`Classical-Haralick-LBP`):**
   - 28-dimensional handcrafted histopathology feature vector: RGB & HSV mean/SD, Gray-Level Co-occurrence Matrix (`GLCM`) Haralick contrast/dissimilarity/homogeneity/energy/correlation, uniform Local Binary Pattern (`LBP`) 10-bin histogram, and Sobel gradient density, standardized + L2-penalised Logistic Regression.
2. **Established Pathology Vision CNN (`DenseNet121-PathCNN`):**
   - Pretrained `torchvision.models.densenet121(weights=DenseNet121_Weights.IMAGENET1K_V1)` feature extractor (`1,024`-d penultimate pooled representation) with L2-regularised linear classification head fitted on `DEV_TSS`.
3. **Pretrained Pathology Foundation Model (`PLIP-ViT-B32`):**
   - Non-gated `vinid/plip` (*Huang et al., Nature Medicine 2023*, SHA `67ade53ddd32`), ViT-B/32 vision encoder pretrained on OpenPath (`208,414` pathology image–text pairs — **0% TCGA WSI pretraining overlap**) with L2-regularised head fitted on `DEV_TSS` (plus zero-shot text-image prompt baseline recorded as secondary).
4. **PERSEPHONE Pathology Pipelines:**
   - **`PERSEPHONE-WSI-Heuristic` (Uncalibrated Optical-Density Baseline):** Unmodified `backend/python/compute/pathology/wsi_engine.py` Ruifrok–Johnston Beer–Lambert H&E optical density nuclear/stromal ratio heuristic (zero learned weights).
   - **`PERSEPHONE-Pathology` (Stain-Deconvolved Physics + Multi-Scale Foundation Fusion):** Combines Beer–Lambert H&E optical density physics features (hematoxylin nuclear OD quantiles, eosin stromal OD quantiles, nuclear-to-stromal OD ratio, local chromatin entropy, OOD glass gate) concatenated with L2-normalized `PLIP` pathology representation and spatial neighborhood context smoothing for dense segmentation, fitted strictly on `DEV_TSS`.

---

## 4. Statistical Rules & Preregistered Promotion Margins

- **Clustering:** `1,000`-replicate **patient-clustered** paired bootstrap (`seed = 20261205`) resampling whole `patient_id` slides with replacement for all BCSS intervals (and patch bootstrap on Mannheim `CRC-VAL-HE-7K` where patient IDs are anonymized across patches).
- **Superiority Rule (`SUPERIORITY_DEMONSTRATED`):** `PERSEPHONE-Pathology` must exceed the strongest external baseline (`max` of `Classical`, `DenseNet121-PathCNN`, and `PLIP-ViT-B32`) on the held-out external hospital split by at least **$\Delta \ge +0.020$** (`AUROC` for classification; `Dice` for segmentation) **AND** the 95% paired patient-clustered bootstrap CI of the difference must lie strictly above `0.000`.
- **Non-Inferiority Rule (`NON_INFERIORITY_DEMONSTRATED`):** If superiority is not met, non-inferiority to the strongest pretrained pathology baseline is demonstrated if the lower bound of the 95% paired patient-clustered bootstrap CI for (`PERSEPHONE` minus strongest baseline) is **`> -0.020`** (`2.0` percentage-point non-inferiority margin).
- **Restriction / Baseline Retention Rule:** If neither superiority nor non-inferiority is met on a task, the winning external baseline is retained (`BASELINE_RETAINED` / `NO_MEANINGFUL_DIFFERENCE`), and PERSEPHONE's claim is explicitly restricted per task and population. `PERSEPHONE-WSI-Heuristic`'s raw performance is reported alongside `PERSEPHONE-Pathology` without deletion.
