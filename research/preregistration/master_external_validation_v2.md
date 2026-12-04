# Preregistration: PERSEPHONE Master External Validation & Benchmark Portfolio (v2.0)

**Date Written:** 2026-12-04  
**Reporting Framework:** TRIPOD+AI & PROBAST+AI  
**Policy:** Real-World Evidence Only — Locked Splits, Same-Case Baselines, No Post-Hoc Tuning

---

## 1. General Rules Across All Benchmarks

1. **Same-Case Rule:** PERSEPHONE and every comparator baseline are scored on the exact same held-out records using identical endpoint definitions and available input features.
2. **Population Separation:** Human clinical cohorts (`HUMAN_CLINICAL_COHORT`), preclinical models (`EXPERIMENTAL_CANCER_MODEL`), curated molecular references (`MOLECULAR_GENOMIC_REFERENCE`), and imaging/pathology datasets (`RADIOLOGY_PATHOLOGY_COLLECTION`) are never pooled.
3. **Verdict Taxonomy:** Every benchmark emits one of five outcomes:
   - `SUPERIORITY_DEMONSTRATED`: Primary 95% confidence interval for improvement over the strongest baseline excludes 0 in the favorable direction AND meets the minimum performance threshold.
   - `NON_INFERIORITY_DEMONSTRATED`: Primary 95% CI lies within the predefined non-inferiority margin while offering a measured safety or parsimony advantage.
   - `NO_MEANINGFUL_DIFFERENCE`: Primary 95% CI includes 0.
   - `INFERIORITY_DEMONSTRATED`: Primary 95% CI excludes 0 against the candidate model.
   - `INSUFFICIENT_EVIDENCE`: Sample size or assay gate prevents test execution.
4. **Promotion Rule:** If a complex PERSEPHONE model does not beat its strongest baseline on the locked test split, the winning baseline remains the deployed implementation and the complex model is archived or gated.

---

## 2. Preregistered Subsystem Benchmarks

### BM-01: Longitudinal PSA Forecasting — Inter-Center Transfer (`Bruchovsky` -> `Shaw`)
- **Dataset:** Canadian IAS Prostate Cohort (`N=90`; `Bruchovsky_et_al` Vancouver `N=72` development center -> `Shaw_et_al` Winnipeg `N=18` independent clinical center), plus locked Cycle-2 (`N=41`) and Cycle-3 (`N=31`) evaluations.
- **Endpoint:** Out-of-sample Cycle-2 log-PSA RMSE (`log(PSA + 0.05)`) on post-initial points (`index >= 1`), plus 80% and 95% prediction interval coverage.
- **Baselines:** `LVCF`, `Linear Extrapolation`, `Shrinkage Single-Exponential`, `Mechanistic Lotka-Volterra (LSODA)`, `Stacked Shrinkage Exponential + LSODA`.
- **Promotion Criterion:** Beats `Shrinkage Single-Exponential` with paired bootstrap 95% CI `< 0` and 95% PI coverage in `[0.85, 1.00]`; otherwise `Shrinkage Single-Exponential` / validated stack is retained.

### BM-02: Solid Tumour RECIST Forecasting — Leave-One-Trial-Out (`Study_1..3` -> `Study_4` & `Study_5`)
- **Dataset:** Ghaffari Laleh et al. 2022 (`N=1,472`; patients with `>= 5` CT scans). Train on `Study_1..3`; independent external trial test on `Study_4` (largest Phase III NSCLC trial) and `Study_5` (Urothelial trial).
- **Endpoint:** Relative target-lesion diameter MAE (`|d_hat - d_obs| / d_baseline`) on the last two held-out CT scans per patient.
- **Baselines:** `Last Value Carried Forward (LVCF)`, `Linear Trend`, `Shrinkage Exponential`, `Stein Regression-Growth`.
- **Promotion Criterion:** Paired 95% CI `< -0.005` vs `LVCF`; otherwise `LVCF` remains the promoted clinical baseline.

### BM-03: Early-On-Treatment Objective Response (`RECIST 1.1 CR/PR`) — External Trial Validation
- **Dataset:** Ghaffari Laleh et al. 2022 (`>= 4` CT scans). Train on `Study_1..3`; external test on `Study_4` and `Study_5`.
- **Inputs:** Baseline diameter `d_0`, Visit-2 percent change `(d_1 - d_0)/d_0`, Visit-2 velocity, treatment arm indicator.
- **Endpoint:** Subsequent RECIST 1.1 Partial/Complete Response (`<= -30%` from baseline on scans `>= 2` — strictly excluding `d_1` from outcome label to prevent leakage).
- **Baselines:** `Clinical Baseline-Size + Arm Logistic`, `Penalised L2 Logistic`, `Random Forest`, `Gradient Boosting`.
- **Promotion Criterion:** External `Study_4` AUROC `>= 0.75`, Brier `<= 0.18`, and paired bootstrap AUROC gain `> 0` over `Clinical Baseline-Size + Arm`.

### BM-04: Clinical Overall Survival Modelling (`TCGA Pan-Cancer CDR` + External ICGC `outcome_v2`)
- **Dataset:** TCGA Pan-Cancer CDR (`N=11,160` deduplicated human patients, 70/30 deterministic patient-barcode holdout across cohorts with `>= 80` cases and `>= 25` deaths) + locked ICGC external cohorts (`PACA-AU`, `OV-AU`, `RECA-EU`).
- **Endpoint:** Overall Survival time-to-death Harrell's C-index and 3-year Brier score.
- **Baselines:** `Age-Only Cox`, `AJCC Stage Strata`, `Penalised L2 Breslow-Cox (Age + Stage)`.
- **Promotion Criterion:** Held-out C-index `>= 0.62` and 3-year Brier `<= 0.24` per cohort; genomic expression risk remains retired per `outcome_v2_report.md`.

### BM-05: Preclinical Xenograft Volume & Genomic Disease Control (`Novartis PDXE`)
- **Dataset:** Gao et al. 2015 Nature Medicine (`277` PDX models, `4,705` curves — strictly `EXPERIMENTAL_CANCER_MODEL`).
- **Endpoint:** Locked 99-model held-out volume RMSE (`pdx.md`) + held-out model disease-control prediction from early curve + treatment vs baseline.

### BM-06: Somatic Genomic Variant & Resistance Interpretation (`Non-Overlapping CGI + OncoKB Benchmark`)
- **Dataset:** Curated oncogenic and resistance alterations from `cgi_biomarkers_snapshot.tsv` + `oncokb_cancer_genes.tsv` disjoint from `VariantAnnotator._CLINVAR_DB` development rules.
- **Baselines:** `Gene-Symbol-Only Matcher` vs `PERSEPHONE Variant + Resistance + Unclear-Fusion Resolver`.
- **Primary Metric:** Exact alteration-level actionability/resistance concordance accuracy and specificity against non-actionable point mutations.

### BM-07: Mutational Signature Deconvolution (`Real TCGA MC3 Somatic Trinucleotide Spectra`)
- **Dataset:** Real human tumour somatic SNV catalogs extracted from `data/tumor_intelligence/genomics/mc3.tsv.gz` (tumours with `>= 60` somatic SNVs across `SKCM`, `LUAD`, `OV`, `UCEC`, `COAD`) mapped against `COSMIC v3.4 SBS96`.
- **Baselines:** `Top-1 Single Signature Cosine`, `Unconstrained Ordinary Least Squares (clipped >= 0)`, `PERSEPHONE Bootstrap-Stabilized NNLS`.
- **Primary Metric:** Held-out half-split mutation spectrum cosine reconstruction similarity & L2 error across real TCGA tumours!

### BM-08: Preclinical Cell-Drug Sensitivity (`GDSC2 Rel 8.4 x DepMap MoBEM`)
- **Dataset:** `GDSC2_fitted_dose_response_24Jul22.csv` joined with `GF_PANCAN_nomedia_mobem.csv` (`70%` train cell lines, `30%` held-out cell lines across 24 drugs).
- **Baselines:** `Target/Mutation Univariate Baseline`, `Ridge`, `ElasticNet`, `HistGradientBoosting`.
- **Primary Metric:** Median per-drug Spearman rank correlation `rho` on held-out cell lines.

### BM-09: CellGemma Native Single-Cell Perturbation & 6-Gate Evaluation
- **Dataset:** `google/cellgemma-e4b` bundled single-cell controls (`A549`, `K562`), `DepMap 24Q4` bulk counts, and `Tahoe-100M` 379-drug metadata.
- **Primary Metric:** Preregistered bulk-vs-pseudobulk residual correlation (`r >= 0.80 * seed_noise_r`), plus exposure audit.

### BM-10: Radiology Physical DICOM Calibration & Multi-Trial RECIST 1.1 Concordance
- **Dataset:** `1,472` real CT lesion trajectories (`Ghaffari Laleh et al. 2022`) + calibrated DICOM Part 10 CT volumes across variable `PixelSpacing` (`0.5–1.25 mm`) and `SliceThickness` (`1.0–5.0 mm`).
- **Baselines:** `Fixed-Threshold 20% Without 5mm Absolute Rule` vs `PERSEPHONE RECIST 1.1 Engine` and `Equivalent-Sphere Analytical Ground Truth` vs `DICOM Feret/Voxel Engine`.

### BM-11: Digital Pathology Cytopathology, External Tissue Calibration & HPA IHC
- **Dataset:** UCI WDBC (`N=114` locked test), PCAWG/CPTAC-3 external tumor-vs-normal RNA/tissue cohorts (`N=230` fresh PCAWG KIRC/LIHC), and HPA v25 IHC reference.
- **Primary Metric:** Locked WDBC AUROC/accuracy and external balanced tumor/normal call rate.

### BM-12: Fresh Independent Clinical Evidence & Shortlist Benchmark (`v6`)
- **Dataset:** `tests/independent_benchmark_v6/` — locked, non-overlapping multi-cancer cases from `cgi_biomarkers_snapshot.tsv` & FDA label contraindications disjoint from `v1..v5` (`test_cases.json`).
- **Baselines:** `Ungated Keyword Retrieval`, `Retrieval Without Resistance/Safety Gate`, `PERSEPHONE Shortlist + Curated Resistance + Deterministic Safety Gate`.
- **Primary Metric:** Unsafe recommendation rate (`<= 2.0%`) and appropriate recommendation/abstention accuracy.

### BM-13: Clinical Trial Criterion-Level Eligibility Matching
- **Dataset:** `16` verified `ClinicalTrials.gov` protocols (`verified_trials.json`) crossed with `48` structured multi-cancer clinical profiles covering exact mutation mismatches (`KRAS G12D` vs `G12C`), closed recruitment (`Active, not recruiting`), organ dysfunction (`eGFR < 30`), CNS metastases, and prior-therapy exclusions.
- **Baselines:** `Keyword Gene+Disease Matcher` vs `PERSEPHONE Criterion-Level Eligibility Engine`.
- **Primary Metric:** Patient-protocol eligibility precision, recall, and F1 against protocol-verified ground truth.

### BM-14: Safety Governance, Provenance Isolation & Replay Tamper Benchmark
- **Dataset:** `60` real-rule pharmacological/organ/PGx test profiles (KDIGO, CTCAE, CPIC `DPYD`/`UGT1A1`, label CYP3A interactions, missing labs) + `40` adversarial `ExperimentManifest` tamper permutations (trajectory perturbation, input mutation, verdict flip, seal corruption).
- **Primary Metric:** Contraindication block recall (`100%` target) and `CaseReplayEngine` tamper detection sensitivity (`100%` target) with `0%` false divergence on unmodified deterministic runs.
