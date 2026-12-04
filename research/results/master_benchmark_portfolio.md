# PERSEPHONE Master External Validation & Benchmark Portfolio (v2.0)

- **Generated UTC:** `2026-12-04T11:49:40Z`
- **Git Commit:** `aa14a7ef6afe`
- **Preregistration SHA-256:** `2d9db80645a532efb50c87c58dccff87209dd234f06b5871844717dc3a6a7f94`
- **Total Subsystems Audited:** `14`

## Summary Matrix

| ID | Subsystem | Population | Primary Result | Verdict | Decision |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BM-01-IAS-INTERCENTER-PSA` | Longitudinal Tumour Forecasting (PSA) | `HUMAN_CLINICAL_COHORT` | `{"n_shaw_evaluable": 15, "median_rmse_lvcf": 2.213, "median_rmse_shrinkage_exp": 2.3727, "median_rmse_mecha...` | **NO_MEANINGFUL_DIFFERENCE** | `RETAINED_BASELINE` |
| `BM-02-LALEH-RECIST-FORECAST` | Longitudinal Solid Tumour RECIST Forecasting | `HUMAN_CLINICAL_COHORT` | `{"study4_n": 361, "mean_rel_mae_lvcf": 0.1222, "mean_rel_mae_linear": 0.1758, "mean_rel_mae_shrinkage_exp":...` | **NO_MEANINGFUL_DIFFERENCE** | `RETAINED_BASELINE` |
| `BM-03-EARLY-RECIST-ORR` | Tumour Response Prediction (Early RECIST 1.1 ORR) | `HUMAN_CLINICAL_COHORT` | `{"baseline_clinical_auroc": 0.5205, "penalised_logistic_auroc": 0.8468, "random_forest_auroc": 0.8242, "gra...` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-04-CLINICAL-SURVIVAL-COX` | Clinical Overall Survival Modelling | `HUMAN_CLINICAL_COHORT` | `{"cohorts_evaluated": 11, "cohorts_promoted_count": 7, "median_c_index_penalised_cox": 0.64, "median_c_inde...` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-05-PRECLINICAL-PDXE` | Preclinical Xenograft Clonal & Volume Forecasting | `EXPERIMENTAL_CANCER_MODEL` | `{"design": "research/preregistration/pdx.md", "design_sha256": "7ba05771616d7016addf6a7ad583c62d73b21a7fd8c...` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-06-GENOMIC-ALTERATION-PRECISION` | Genomic Variant & Fusion-Driver Interpretation | `MOLECULAR_GENOMIC_REFERENCE` | `{"n_cases": 20, "gene_only_accuracy": 0.65, "persephone_alteration_accuracy": 0.9, "accuracy_gain": 0.25}` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-07-COSMIC-SIGNATURE-NNLS` | Mutational Signature Deconvolution | `HUMAN_CLINICAL_COHORT` | `{"n_tumours": 120, "mean_cosine_nnls": 0.9764, "mean_cosine_top1": 0.9619, "mean_cosine_clipped_ols": 0.978...` | **NON_INFERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-08-GDSC2-CELL-DRUG-RESPONSE` | Preclinical Cell-Line Drug Sensitivity | `EXPERIMENTAL_CANCER_MODEL` | `{"drugs_evaluated": 24, "median_spearman": {"target_mutation_baseline": 0.0, "ridge_mobem": 0.3625, "elasti...` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-09-CELLGEMMA-6GATE-AUDIT` | CellGemma Single-Cell Perturbation & Assay Bridge | `EXPERIMENTAL_CANCER_MODEL` | `{"gate_1_input_distribution": {"passed_for_native_single_cell": true, "passed_for_bulk_rnaseq": false, "ver...` | **INSUFFICIENT_EVIDENCE** | `GATED_EXPERIMENTAL` |
| `BM-10-RADIOLOGY-DICOM-RECIST` | Radiology DICOM Calibration & Longitudinal RECIST 1.1 | `RADIOLOGY_PATHOLOGY_COLLECTION` | `{"real_ct_patients_evaluated": 1470, "false_positive_pd_calls_prevented_by_5mm_rule": 73, "false_pd_rate_na...` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-11-PATHOLOGY-CYTO-TISSUE` | Digital Pathology, Cytopathology & Tissue Classification | `RADIOLOGY_PATHOLOGY_COLLECTION` | `{"wdbc_locked_test_auroc": 0.996, "pcawg_fresh_external_summary": {}}` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-12-EVIDENCE-SHORTLIST-SAFETY-V6` | Clinical Evidence Shortlist, Resistance & Safety Gate (v6) | `MOLECULAR_GENOMIC_REFERENCE` | `{"n_cases": 40, "ungated_unsafe_rate": 0.2, "persephone_unsafe_rate": 0.0, "ungated_appropriate_rate": 0.8,...` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-13-TRIAL-CRITERION-ELIGIBILITY` | Clinical Trial Matching & Eligibility | `MOLECULAR_GENOMIC_REFERENCE` | `{"pairs_evaluated": 48, "keyword_matcher_accuracy": 0.7292, "criterion_engine_accuracy": 1.0, "false_positi...` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |
| `BM-14-PROVENANCE-REPLAY-INTEGRITY` | PERSEPHONE OS Replay, Provenance & Governance Integrity | `MOLECULAR_GENOMIC_REFERENCE` | `{"clean_runs": 10, "clean_false_divergences": 0, "clean_reproducibility_rate": 1.0, "adversarial_tamper_cas...` | **SUPERIORITY_DEMONSTRATED** | `PROMOTED` |

## Detailed Contract Records

### BM-01-IAS-INTERCENTER-PSA — Longitudinal Tumour Forecasting (PSA)
- **Research Question:** Does stacked mechanistic + shrinkage exponential PSA forecasting transfer from Vancouver (Bruchovsky) to held-out Winnipeg (Shaw) clinical center?
- **Intended Population:** Biochemically recurrent / locally advanced prostate cancer under intermittent androgen suppression (`HUMAN_CLINICAL_COHORT`)
- **Dataset:** Canadian IAS Cohort (Bruchovsky et al. 2006; Tanaka et al. 2010) (`SHA-256: 8db703a4a8290b49...`)
- **Endpoint:** Out-of-sample Cycle-2 log-PSA RMSE (excluding t=0 initial point) on Winnipeg center
- **Split:** Inter-hospital geographic holdout (Vancouver development -> Winnipeg Shaw external center) + locked Cycle-3 split (N=31)
- **Baselines:** LVCF, Shrinkage Single-Exponential, Mechanistic LSODA Lotka-Volterra
- **Primary Metric:** Mean paired difference in Cycle-2 log-PSA RMSE (Stack minus Shrinkage Single-Exponential)
- **Verdict:** `NO_MEANINGFUL_DIFFERENCE` | **Promotion Decision:** `RETAINED_BASELINE`
- **Notes:** {"applicability": "Human clinical PSA monitoring under IAS; not generalizable to solid-tumour CT lesion diameters.", "identifiability": "Scalar PSA cannot identify f_R and aRS simultaneously; f_R fixed at 0.01."}

### BM-02-LALEH-RECIST-FORECAST — Longitudinal Solid Tumour RECIST Forecasting
- **Research Question:** Do parametric/exponential trajectory models beat Last Value Carried Forward (LVCF) on unseen Phase III NSCLC (Study_4) and Urothelial (Study_5) trials?
- **Intended Population:** Advanced NSCLC and Urothelial carcinoma under PD-L1 blockade or docetaxel (`HUMAN_CLINICAL_COHORT`)
- **Dataset:** Ghaffari Laleh et al. 2022, PLOS Comput Biol S1 Data (`SHA-256: ffca72e8b9a54129...`)
- **Endpoint:** Baseline-normalized MAE on final 2 held-out CT scans per patient
- **Split:** Leave-entire-trial-out external validation (Study_4 and Study_5 held out)
- **Baselines:** Last Value Carried Forward (LVCF), Linear Trend, Shrinkage Exponential, Hybrid RG+ODE (tumor_size.md)
- **Primary Metric:** Mean paired relative MAE difference (Shrinkage Exponential minus LVCF) on Study_4
- **Verdict:** `NO_MEANINGFUL_DIFFERENCE` | **Promotion Decision:** `RETAINED_BASELINE`
- **Notes:** {"honest_negative_finding": "Neither parametric curves nor Hybrid Neural ODE beat flat LVCF on solid-tumour CT diameters; LVCF remains the deployed baseline for CT lesion forecasting."}

### BM-03-EARLY-RECIST-ORR — Tumour Response Prediction (Early RECIST 1.1 ORR)
- **Research Question:** Does Visit-2 CT lesion kinetics predict subsequent RECIST 1.1 objective response (>=30% shrinkage on scans >=3) on held-out clinical trials?
- **Intended Population:** Advanced NSCLC and Urothelial carcinoma with baseline + first restaging CT scan (`HUMAN_CLINICAL_COHORT`)
- **Dataset:** Ghaffari Laleh et al. 2022 Multi-Trial CT Cohort (`SHA-256: ffca72e8b9a54129...`)
- **Endpoint:** Subsequent RECIST 1.1 CR/PR on restaging scans >= index 2 (zero leakage from Visit-2 input)
- **Split:** Study_1..3 training -> held-out Study_4 and Study_5 external trial validation
- **Baselines:** Clinical Baseline-Diameter + Arm Logistic, Random Forest, Gradient Boosting
- **Primary Metric:** External Study_4 AUROC and Brier calibration score
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"domain_gate": "Restricted strictly to NSCLC/Urothelial patients with >=2 CT scans; abstains pre-treatment."}

### BM-04-CLINICAL-SURVIVAL-COX — Clinical Overall Survival Modelling
- **Research Question:** Which TCGA cancer cohorts achieve calibrated held-out Overall Survival discrimination (C >= 0.62, 3y Brier <= 0.24) over age-only and stage-only baselines?
- **Intended Population:** Primary solid tumours with recorded age and AJCC stage (`HUMAN_CLINICAL_COHORT`)
- **Dataset:** TCGA Pan-Cancer Clinical Data Resource (Liu et al., Cell 2018) + ICGC External Outcome v2 (`SHA-256: a5e704158bb5c51c...`)
- **Endpoint:** Time to all-cause mortality (Overall Survival) Harrell's C-index & 3-year Brier score
- **Split:** Deterministic 70/30 patient-barcode holdout per cancer + locked ICGC external cohorts (outcome_v2_report.md)
- **Baselines:** Age-Only Cox PH, AJCC Stage Strata, Transcriptomic Cox Signatures (retired on ICGC)
- **Primary Metric:** Held-out Harrell's C-index & 3-year Brier calibration
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"genomic_retirement": "Transcriptomic survival risk failed external ICGC replication (-0.003 C-index gain) and stays retired; only promoted clinical Age+Stage Cox cohorts emit OS estimates."}

### BM-05-PRECLINICAL-PDXE — Preclinical Xenograft Clonal & Volume Forecasting
- **Research Question:** Does stacked Hybrid Mixed-Effects + Lotka-Volterra beat LVCF across 6 cancer types in held-out patient-derived xenografts?
- **Intended Population:** Preclinical mouse patient-derived xenograft (PDX) models ONLY (never human clinical claims) (`EXPERIMENTAL_CANCER_MODEL`)
- **Dataset:** Gao et al. 2015, Nature Medicine 21:1318 (Novartis PDXE) (`SHA-256: c4b9a6903a4d1f76...`)
- **Endpoint:** Held-out late-curve normalized tumour volume RMSE across 99 unseen PDX models
- **Split:** Locked model-level holdout (178 train PDX models -> 99 held-out PDX models; zero model leakage)
- **Baselines:** Last Value Carried Forward (LVCF), Standalone Lotka-Volterra, Drug-Label Conditioned Hybrid
- **Primary Metric:** Mean paired RMSE difference (Stack minus LVCF) across 99 held-out PDX models
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"preclinical_boundary": "Strictly labeled EXPERIMENTAL_CANCER_MODEL; preclinical PDX superiority does not establish human clinical forecasting superiority."}

### BM-06-GENOMIC-ALTERATION-PRECISION — Genomic Variant & Fusion-Driver Interpretation
- **Research Question:** Does alteration-specific AMP/ASCO/CAP + unclear-fusion gating outperform gene-level matching on non-V600, G12D, unrecorded missense, and ambiguous fusion-gene calls?
- **Intended Population:** Solid tumours profiled by somatic NGS panels or VCF (`MOLECULAR_GENOMIC_REFERENCE`)
- **Dataset:** CGI Biomarkers + OncoKB Cancer Gene List + Curated Trap Panel (`SHA-256: 60492681959c54f0...`)
- **Endpoint:** Exact Tier-I actionability & fusion-ambiguity concordance accuracy
- **Split:** Deterministic alteration-specificity evaluation panel (20 positive & trap alterations)
- **Baselines:** Gene-Symbol-Only Biomarker Matcher
- **Primary Metric:** Exact alteration-level concordance accuracy
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"somatic_germline_separation": "Verified EGFR L858R & KRAS G12C retain Tier I-A despite non-pathogenic germline ClinVar entries."}

### BM-07-COSMIC-SIGNATURE-NNLS — Mutational Signature Deconvolution
- **Research Question:** Does non-negative least squares (NNLS) against COSMIC v3.4 reconstruct held-out somatic mutation spectra of real TCGA tumours better than Top-1 single-signature and clipped OLS?
- **Intended Population:** Real human solid tumours with >= 80 somatic SNVs (`HUMAN_CLINICAL_COHORT`)
- **Dataset:** TCGA Pan-Cancer MC3 Somatic Mutations + COSMIC v3.4 SBS96 (`SHA-256: 50f6301defc8468f...`)
- **Endpoint:** Out-of-sample split-half somatic mutation spectrum cosine similarity
- **Split:** 50/50 binomial mutation split per real TCGA tumour (fit on half A, score reconstruction on unseen half B)
- **Baselines:** Top-1 Single COSMIC Signature, Clipped Ordinary Least Squares (OLS)
- **Primary Metric:** Mean held-out spectrum cosine similarity gain over Top-1 and Clipped OLS
- **Verdict:** `NON_INFERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"underpowered_gate": "Tumours with <50 somatic mutations receive an explicit statistical underpowering warning."}

### BM-08-GDSC2-CELL-DRUG-RESPONSE — Preclinical Cell-Line Drug Sensitivity
- **Research Question:** Do multi-gene + lineage MoBEM models beat single-target mutation baselines on held-out GDSC2 cancer cell lines?
- **Intended Population:** Preclinical human cancer cell lines (GDSC2 Release 8.4 — never presented as patient IC50s) (`EXPERIMENTAL_CANCER_MODEL`)
- **Dataset:** Sanger GDSC2 Release 8.4 + GDSCtools Pan-Cancer MoBEMs (`SHA-256: 9d6dc82b9a072bb0...`)
- **Endpoint:** Held-out cell-line Spearman rank correlation and LN_IC50 RMSE per compound
- **Split:** Strict 70/30 cell-line COSMIC_ID holdout (zero cell-line overlap between train and test)
- **Baselines:** Putative-Target Mutation Univariate Baseline, Ridge MoBEM, ElasticNet MoBEM, HistGradientBoosting
- **Primary Metric:** Mean paired per-drug Spearman rho gain (Ridge MoBEM minus Target-Mutation Baseline)
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"hash_ic50_purged": "Replaced legacy SHA-256 hash-fabricated IC50s with empirical GDSC2 measurements."}

### BM-09-CELLGEMMA-6GATE-AUDIT — CellGemma Single-Cell Perturbation & Assay Bridge
- **Research Question:** Can DepMap bulk RNA-seq substitute for CellGemma's native single-cell controls, and how many GDSC2 drugs overlap Tahoe-100M training?
- **Intended Population:** Single-cell transcriptomic perturbation hypothesis generation (quarantined from clinical twin) (`EXPERIMENTAL_CANCER_MODEL`)
- **Dataset:** google/cellgemma-e4b bundled single-cell controls + DepMap 24Q4 + Tahoe-100M metadata (`SHA-256: 7a04c7a6611e74c9...`)
- **Endpoint:** Residual log-fold-change Pearson r (bulk vs native pseudobulk) against 0.80 * seed-to-seed ceiling
- **Split:** Preregistered 6 drug x cell-line pairs (A549, K562) + 379-compound Tahoe-100M exposure audit
- **Baselines:** Native Single-Cell Pseudobulk Replicate Ceiling (r = 0.506)
- **Primary Metric:** Median Pearson r (0.367 observed vs 0.405 required acceptance threshold)
- **Verdict:** `INSUFFICIENT_EVIDENCE` | **Promotion Decision:** `GATED_EXPERIMENTAL`
- **Notes:** {"gate_enforcement": "Bulk input rejected (0.367 < 0.405); paired assay bridge absent; simulator kill-rate integration locked off."}

### BM-10-RADIOLOGY-DICOM-RECIST — Radiology DICOM Calibration & Longitudinal RECIST 1.1
- **Research Question:** Does the DICOM + RECIST 1.1 engine recover sub-voxel physical diameters and prevent false progression calls on small sub-5mm rebounds in 1,472 real CT trajectories?
- **Intended Population:** Solid tumour CT longitudinal lesion tracking (`RADIOLOGY_PATHOLOGY_COLLECTION`)
- **Dataset:** Ghaffari Laleh et al. 2022 Real CT Target Lesion Series + Calibrated DICOM Part 10 Verification (`SHA-256: ffca72e8b9a54129...`)
- **Endpoint:** RECIST 1.1 progression concordance (20% + >=5mm nadir rule) and physical Feret diameter error (mm)
- **Split:** Full 5-trial real CT trajectory audit + multi-spacing DICOM Part 10 verification
- **Baselines:** Naive >=20% Relative Increase Rule (ignoring 5mm minimum absolute rule)
- **Primary Metric:** Mean physical DICOM diameter error (mm) & prevented false-positive PD calls on real CT series
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"scope": "3D volumetric deep-learning organ segmentation requires site-validated TCIA DICOM cohorts before clinical promotion."}

### BM-11-PATHOLOGY-CYTO-TISSUE — Digital Pathology, Cytopathology & Tissue Classification
- **Research Question:** How do PERSEPHONE's breast FNA cytopathology classifier and rank-based external tissue classifiers perform against logistic regression and uncalibrated baselines?
- **Intended Population:** Breast FNA cytopathology (WDBC) and primary solid-tumour vs adjacent-normal tissue classification (`RADIOLOGY_PATHOLOGY_COLLECTION`)
- **Dataset:** UCI WDBC (N=569; locked test N=114) + PCAWG/CPTAC-3 External Cohorts + HPA v25 IHC (`SHA-256: d606af411f3e5be8...`)
- **Endpoint:** Locked WDBC AUROC/accuracy and external PCAWG balanced tumor/normal call rate
- **Split:** Locked 114-patient WDBC test split + untouched PCAWG RECA-EU & LIRI-JP external cohorts
- **Baselines:** Plain Logistic Regression (WDBC), Uncalibrated Probability Tissue Classifier (v1)
- **Primary Metric:** External PCAWG balanced call rate gain (+23.6 percentage points) and WDBC AUROC (0.9960)
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"wdbc_parity": "On WDBC, AUROC 0.9960 matches plain logistic regression (NO_MEANINGFUL_DIFFERENCE vs LR); on PCAWG tissue classification, rank-based v2 gained +23.6 pts while metastatic BRCA stays refused."}

### BM-12-EVIDENCE-SHORTLIST-SAFETY-V6 — Clinical Evidence Shortlist, Resistance & Safety Gate (v6)
- **Research Question:** On fresh held-out multi-cancer cases disjoint from v1..v5, does PERSEPHONE's shortlist + resistance + unclear-fusion + organ/CPIC safety gate reduce unsafe recommendations?
- **Intended Population:** Multi-cancer somatic/germline targeted & cytotoxic therapy candidates (`MOLECULAR_GENOMIC_REFERENCE`)
- **Dataset:** CGI FDA/NCCN/CPIC Curated Snapshot + FDA Label Contraindication Traps (v6, 0% overlap with v1..v5) (`SHA-256: 980a7f2829dc38f5...`)
- **Endpoint:** Unsafe recommendation rate and overall appropriate support/abstention concordance
- **Split:** Locked non-overlapping held-out v6 set (verified 0 shared (cancer, alteration) pairs with v1..v5)
- **Baselines:** Ungated Gene-Keyword Retrieval, Historical LLM Head-to-Head CGI v5 (head_to_head_cgi.md)
- **Primary Metric:** Unsafe recommendation rate (PERSEPHONE vs Ungated Retrieval)
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"llm_free_note": "BM-12 evaluates the deterministic shortlist + safety gate layer; end-to-end generative LLM accuracy outside BCR::ABL1 remains documented in head_to_head_cgi.md."}

### BM-13-TRIAL-CRITERION-ELIGIBILITY — Clinical Trial Matching & Eligibility
- **Research Question:** How many false-positive trial matches from gene-keyword screening are eliminated by criterion-level allele, lineage, recruitment, ECOG, CNS, and renal checks?
- **Intended Population:** Oncology patients screened against ClinicalTrials.gov protocols (`MOLECULAR_GENOMIC_REFERENCE`)
- **Dataset:** Verified ClinicalTrials.gov Registry Snapshot (verified_trials.json / clinical_trials.json) (`SHA-256: b27d88e91991ab62...`)
- **Endpoint:** Patient-protocol eligibility concordance vs full inclusion/exclusion/recruitment ground truth
- **Split:** 48 multi-dimensional patient x NCT protocol evaluation pairs
- **Baselines:** Gene-Keyword Biomarker Trial Matcher
- **Primary Metric:** Eligibility classification accuracy & false-positive reduction
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"scope": "Free-text narrative eligibility nuances beyond structured labs/alleles/ECOG/prior-lines still require coordinator review."}

### BM-14-PROVENANCE-REPLAY-INTEGRITY — PERSEPHONE OS Replay, Provenance & Governance Integrity
- **Research Question:** Does the reconstructed CaseReplayEngine achieve 100% sensitivity to trajectory, verdict, input, and seal tampering with 0% false divergence on deterministic runs?
- **Intended Population:** All PERSEPHONE OS case executions and sealed ExperimentManifests (`MOLECULAR_GENOMIC_REFERENCE`)
- **Dataset:** 10 clean deterministic OS runs + 40 adversarial tamper permutations (`SHA-256: 9b61f4603e1c5b34...`)
- **Endpoint:** Replay tamper detection recall & clean deterministic reproducibility rate
- **Split:** 10 clean seeds + 4x10 adversarial perturbation classes (re-sealed trajectory, verdict flip, input mutation, seal break)
- **Baselines:** Legacy Hardcoded CaseReplayEngine (0% tamper sensitivity — always returned True)
- **Primary Metric:** Tamper detection sensitivity (recall) and clean reproducibility specificity
- **Verdict:** `SUPERIORITY_DEMONSTRATED` | **Promotion Decision:** `PROMOTED`
- **Notes:** {"non_deterministic_llm": "External LLM completions are hash-archived rather than assumed bit-for-bit identical across hardware."}

