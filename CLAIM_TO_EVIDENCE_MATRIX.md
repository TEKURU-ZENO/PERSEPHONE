# PERSEPHONE Claim-to-Evidence Contract Matrix

Every promoted, baseline-retained, or restricted capability in PERSEPHONE is governed by a machine-validated `ClaimToEvidenceContract` (`backend/python/compute/clinical_validation/benchmark_registry.py`), which **automatically rejects `SUPERIORITY_DEMONSTRATED` if external validation artifacts are absent or empty (`{}`)**.

| Claim ID | Module / Agent | Intended Population | Benchmarks | Classification | Impl. / Sci. Status | Effect Size & 95% CI | Deployment Restriction |
|---|---|---|---|---|---|---|---|
| `CLM-01-PSA-FORECAST` | Longitudinal PSA Twin (`calibrated_twin.py` / `fit_ias.py`) | Biochemically recurrent prostate cancer under intermittent androgen suppression (>=3 serial PSA measurements) | `BM-01-IAS-INTERCENTER-PSA` | **`BASELINE_RETAINED`** | `complete` / `inconclusive` | Cycle-2 Winnipeg Stack minus Exp: +1.4954 (95% CI [+0.7817, +2.1735], baseline retained); Cycle-3 ST minus SE: -0.4460 (95% CI [-0.8434, -0.0917]) | Refuses <3 serial observations; Shrinkage Exponential/LVCF deployed as default Cycle-2 forecast; adaptive vs continuous simulations labeled SANDBOX_SIMULATION_HYPOTHESIS. |
| `CLM-02-RECIST-TRAJECTORY` | Solid-Tumour CT Trajectory Forecaster (`tumor_size` / `hybrid_ode`) | Advanced NSCLC and Urothelial carcinoma patients undergoing restaging CT scans | `BM-02-LALEH-RECIST-FORECAST` | **`BASELINE_RETAINED`** | `complete` / `inconclusive` | Shrinkage Exp minus LVCF: +0.0431 (95% CI [+0.0305, +0.0574]); Hybrid ODE minus LVCF: -0.0007 | LVCF retained as the sole default solid-tumour CT diameter trajectory baseline. |
| `CLM-03-EARLY-ORR` | Early On-Treatment RECIST 1.1 ORR Predictor (`outcome_models.py`) | Advanced NSCLC and Urothelial carcinoma patients with baseline and first restaging CT scan under PD-L1 blockade or docetaxel | `BM-03-EARLY-RECIST-ORR` | **`SUPERIORITY_DEMONSTRATED`** | `complete` / `demonstrated` | OAK AUROC 0.8468 vs 0.5205 baseline (+0.3263 gain, Brier 0.1370, AUPRC 0.7862); IMvigor210 AUROC 0.8712 | Strictly gated to LUAD/LUSC/BLCA with >=2 CT scans; automatically abstains pre-treatment and in all other histologies. |
| `CLM-04-CLINICAL-SURVIVAL` | Clinical Actuarial Overall Survival Engine (`outcome_models.py`) | Primary solid-tumour patients in promoted TCGA histologies with recorded age and AJCC stage | `BM-04-CLINICAL-SURVIVAL-COX` | **`EXTERNAL_VALIDATION_PENDING`** | `complete` / `non_inferior` | Median C-index 0.6400 vs 0.5494 Age-Only across 11 cohorts; UCEC Stage-Only (0.7542) > Age+Stage Cox (0.7200) | Labeled population actuarial survival only; abstains on unpromoted cancers and missing age/stage; genomic survival risk disabled. |
| `CLM-05-PDX-PRECLINICAL` | Preclinical Xenograft Clonal Dynamics (`pdx` Hybrid Mixed-Effects + LV Stack) | Preclinical mouse patient-derived xenograft (PDX) models ONLY (`EXPERIMENTAL_CANCER_MODEL`) | `BM-05-PRECLINICAL-PDXE` | **`SUPERIORITY_DEMONSTRATED`** | `complete` / `demonstrated` | ST minus LV: -0.1223 (95% CI [-0.1445, -0.0988], 84/99 model wins, p < 1e-6) | Strictly confined to EXPERIMENTAL_CANCER_MODEL preclinical research; never extrapolated to human clinical tumour forecasts. |
| `CLM-06-MOLECULAR-SIGNATURES-GDSC` | Somatic Variant Tiering, COSMIC v3.4 NNLS & GDSC2 Preclinical Sensitivity (`genomics/`, `pharmacogenomics/`) | Somatic VCF/NGS tumour profiles (`MOLECULAR_GENOMIC_REFERENCE`) and GDSC2 cancer cell lines (`EXPERIMENTAL_CANCER_MODEL`) | `BM-06-GENOMIC-ALTERATION-PRECISION`, `BM-07-COSMIC-SIGNATURE-NNLS`, `BM-08-GDSC2-CELL-DRUG-RESPONSE` | **`SUPERIORITY_DEMONSTRATED`** | `complete` / `demonstrated` | BM-08 Spearman gain +0.3449 (95% CI [+0.3062, +0.3817]); BM-07 NNLS cosine 0.9764 (-0.0016 vs Clipped OLS, +0.0145 vs Top-1) | GDSC2 IC50s labeled EXPERIMENTAL_MEASUREMENT with confidence=None; VCF GRCh37/GRCh38 build mismatch blocked. |
| `CLM-07-CELLGEMMA-QUARANTINE` | CellGemma Single-Cell Perturbation Sandbox (`cell_response/gates.py`) | Native single-cell perturbation hypothesis exploration ONLY (`SANDBOX_SIMULATION_HYPOTHESIS`) | `BM-09-CELLGEMMA-6GATE-AUDIT` | **`GATED_EXPERIMENTAL`** | `complete` / `insufficient` | Observed median r = 0.367 vs 0.4049 required (-0.0379 below gate) | Hard-quarantined (`allow_clinical_or_twin_integration = False`); bulk inputs rejected. |
| `CLM-08-RADIOLOGY-DICOM-RECIST` | Radiology DICOM Part 10 Geometry & RECIST 1.1 Tracker (`imaging/dicom_engine.py`) | De-identified 2D axial CT target-lesion measurements and longitudinal RECIST 1.1 sum-of-diameters series | `BM-10-RADIOLOGY-DICOM-RECIST` | **`EXTERNAL_VALIDATION_PENDING`** | `complete` / `non_inferior` | 73/1,470 (4.97%) false PD calls prevented; physical phantom diameter mean error 0.848 mm (max 1.25 mm) | PHI-bearing DICOM headers rejected; 3D volumetric auto-segmentation not claimed. |
| `CLM-09-DIGITAL-PATHOLOGY` | Digital Pathology Stain-Deconvolved Physics + PLIP Fusion (`pathology/stain_foundation_fusion.py` & `wsi_engine.py`) | De-identified FFPE H&E diagnostic breast carcinoma whole-slide ROIs (0.25 um/px) and colorectal H&E patches (0.50 um/px) | `BM-11-PATHOLOGY-CYTO-TISSUE` | **`NO_MEANINGFUL_DIFFERENCE`** | `complete` / `inconclusive` | Unseen-hospital AUROC delta +0.0053 [-0.0291, 0.0483]; External ROI Dice delta -0.0218 [-0.1077, 0.0348]; Mannheim CRC AUROC delta +0.0187 [0.015, 0.0225] | Pathologist review required; blank/unstained slides (<5% tissue) refused; WDBC/PCAWG/HPA v25 preserved strictly in their non-WSI roles. |
| `CLM-10-EVIDENCE-SAFETY-GATE` | Retrieval-First Evidence Pipeline, Entailment & Deterministic Safety Gate (`evidence_rag/`, `safety_gate.py`) | De-identified solid and hematologic oncology cases evaluated for biomarker-guided therapy safety | `BM-12-EVIDENCE-SHORTLIST-SAFETY-V6` | **`SUPERIORITY_DEMONSTRATED`** | `complete` / `demonstrated` | CGI v5 (N=51): 2.0% vs 39.2% unsafe (-37.2 pts); v6 (N=40, 0% overlap): 0.0% vs 20.0% unsafe (-20.0 pts) | Demonstrated claim is specifically safety/contraindication reduction (not autonomous prescribing); mandatory clinician sign-off on all outputs. |
| `CLM-11-TRIAL-ELIGIBILITY` | Tri-State Clinical Trial Eligibility Engine (`trials/eligibility_extractor.py` & `tri_state_matcher.py`) | Oncology trial prescreening candidates against frozen ClinicalTrials.gov protocols | `BM-13-TRIAL-CRITERION-ELIGIBILITY` | **`NO_MEANINGFUL_DIFFERENCE`** | `complete` / `inconclusive` | Criterion Macro-F1 delta vs DeBERTa-v3: +0.0035 (95% CI [-0.049, 0.0592]); Patient-Trial FPER: 0.00% (0/26) vs 15.38% (4/26) | Coordinator prescreening support only; emits INDETERMINATE whenever protocol-required labs/ECOG/history are missing. |
| `CLM-12-OS-REPLAY-GOVERNANCE` | PERSEPHONE OS Kernel, Provenance & Encrypted Case Store (`os/kernel.py`, `replay.py`, `case_store.py`) | Platform systems integrity, auditability, and HIPAA Safe-Harbor de-identified storage | `BM-14-PROVENANCE-REPLAY-INTEGRITY` | **`NON_INFERIORITY_DEMONSTRATED`** | `complete` / `demonstrated` | 40/40 (100%) tamper recall; 10/10 (100%) deterministic replay reproducibility | Engineering & cryptographic governance verification only — never cited as clinical diagnostic/therapeutic efficacy. |

## Detailed Claim Contracts & Known Failure Modes

### `CLM-01-PSA-FORECAST` — Longitudinal PSA Twin (`calibrated_twin.py` / `fit_ias.py`)
- **Exact Claim:** Shrinkage single-exponential / LVCF baselines are retained for inter-center Cycle-2 PSA forecasting (Winnipeg N=15), while stacked mechanistic+mixed-effects reduces intra-patient Cycle-3 error (-0.446 log-PSA RMSE, N=31).
- **Dataset Hashes:** `{"IAS_PROSTATE": "8db703a4a8290b49535ce1975f67922334e1a1118a9b56618bcd635d4b4c87c6"}`
- **External Baselines:** `LVCF`, `Shrinkage Single-Exponential`, `Standalone LSODA Lotka-Volterra`
- **Primary Endpoint:** Out-of-sample Cycle-2 (inter-center) & Cycle-3 (locked split) log-PSA RMSE
- **Known Failure Modes:** Scalar PSA cannot identify f_R and aRS jointly; PI95 empirical coverage is 67.2% under inter-center shift.
- **Deployment Restriction:** Refuses <3 serial observations; Shrinkage Exponential/LVCF deployed as default Cycle-2 forecast; adaptive vs continuous simulations labeled SANDBOX_SIMULATION_HYPOTHESIS.

### `CLM-02-RECIST-TRAJECTORY` — Solid-Tumour CT Trajectory Forecaster (`tumor_size` / `hybrid_ode`)
- **Exact Claim:** Flat Last Value Carried Forward (LVCF) outperforms parametric exponential curves and ties Hybrid Neural ODEs on unseen Phase III NSCLC and Urothelial CT target-lesion trajectories.
- **Dataset Hashes:** `{"LALEH_RECIST": "ffca72e8b9a54129d2245c315ba89d8169e63dbd2c971119a63f454e5fe63e3d"}`
- **External Baselines:** `LVCF`, `Linear Trend`, `Shrinkage Exponential`, `Hybrid RG+ODE`
- **Primary Endpoint:** Baseline-normalized MAE on final 2 held-out CT scans (Study_4 OAK N=361, Study_5 IMvigor210 N=73)
- **Known Failure Modes:** Non-monotonic immunotherapy pseudoprogression and plateau dynamics defeat parametric extrapolations.
- **Deployment Restriction:** LVCF retained as the sole default solid-tumour CT diameter trajectory baseline.

### `CLM-03-EARLY-ORR` — Early On-Treatment RECIST 1.1 ORR Predictor (`outcome_models.py`)
- **Exact Claim:** L2-penalised logistic kinetic modelling of baseline + first-restaging CT diameter predicts subsequent RECIST 1.1 objective response (>=30% shrinkage on scans >=3) across held-out Phase III OAK (NSCLC) and IMvigor210 (Urothelial) trials.
- **Dataset Hashes:** `{"LALEH_RECIST": "ffca72e8b9a54129d2245c315ba89d8169e63dbd2c971119a63f454e5fe63e3d"}`
- **External Baselines:** `Baseline-Size + Arm Logistic`, `Random Forest`, `Gradient Boosting`
- **Primary Endpoint:** External trial AUROC, AUPRC, and Brier score on subsequent scans >= Visit 3
- **Known Failure Modes:** Not identifiable from single pre-treatment scan; unvalidated outside NSCLC/Urothelial cohorts.
- **Deployment Restriction:** Strictly gated to LUAD/LUSC/BLCA with >=2 CT scans; automatically abstains pre-treatment and in all other histologies.

### `CLM-04-CLINICAL-SURVIVAL` — Clinical Actuarial Overall Survival Engine (`outcome_models.py`)
- **Exact Claim:** Penalised Breslow-Cox Age+Stage models provide calibrated 3-year population actuarial Overall Survival estimates in 6 TCGA cohorts (BRCA, COAD, KIRC, LUAD, LUSC, OV) on internal 70/30 holdouts; external hospital cohort validation remains pending and transcriptomic risk remains retired.
- **Dataset Hashes:** `{"TCGA_CDR": "a5e704158bb5c51cded8a368accd999dfb259d428e88bbb0c4386078c5df9617"}`
- **External Baselines:** `Age-Only Cox PH`, `AJCC Stage Strata`, `Retired Transcriptomic Signatures (ICGC delta -0.003)`
- **Primary Endpoint:** Held-out Harrell's C-index and 3-year Brier calibration
- **Known Failure Modes:** Population-level baseline prognosis only (does not model treatment effect); BLCA, HNSC, PAAD, SKCM fail C>=0.62/Brier<=0.24 gate; UCEC favors Stage-only.
- **Deployment Restriction:** Labeled population actuarial survival only; abstains on unpromoted cancers and missing age/stage; genomic survival risk disabled.

### `CLM-05-PDX-PRECLINICAL` — Preclinical Xenograft Clonal Dynamics (`pdx` Hybrid Mixed-Effects + LV Stack)
- **Exact Claim:** Stacked Hybrid Mixed-Effects + Lotka-Volterra volume forecasting outperforms standalone Lotka-Volterra/LVCF across 99 held-out preclinical mouse PDX models within represented cancer histologies.
- **Dataset Hashes:** `{"NOVARTIS_PDXE": "c4b9a6903a4d1f76e3ddca4199039776d56bb99970aa5b7abe4f3abd732a0c6d"}`
- **External Baselines:** `Standalone Lotka-Volterra / LVCF`, `Shrinkage Exponential`, `Linear Mixed-Effects`, `Drug-Conditioned Hybrid`
- **Primary Endpoint:** Late-curve normalized tumour volume RMSE across 99 unseen PDX models (1,600 test curves)
- **Known Failure Modes:** Leave-histology-out transfer failed on PDAC (+0.1179 worse than LV); drug-name conditioning degraded RMSE by +0.1040.
- **Deployment Restriction:** Strictly confined to EXPERIMENTAL_CANCER_MODEL preclinical research; never extrapolated to human clinical tumour forecasts.

### `CLM-06-MOLECULAR-SIGNATURES-GDSC` — Somatic Variant Tiering, COSMIC v3.4 NNLS & GDSC2 Preclinical Sensitivity (`genomics/`, `pharmacogenomics/`)
- **Exact Claim:** Alteration-specific AMP/ASCO/CAP gating eliminates gene-level false Tier-I calls, NNLS reconstructs unseen somatic SNV spectra non-inferiorly to unconstrained OLS (+0.0145 over Top-1), and multi-gene Ridge MoBEM outperforms single-target mutation baselines on held-out GDSC2 cell lines (+0.3449 Spearman rho).
- **Dataset Hashes:** `{"CGI_BIOMARKERS": "60492681959c54f0f980dc73459b142df9ba0067139986259577256777407d01", "TCGA_MC3": "50f6301defc8468fb4bdb7407236d75545edaade3bb73778da3c4bb954485cc6", "COSMIC_SBS96": "f9150fe1f39ee695c215d171255c1d8ab893634c03e7e8f16b3e73cdedc91de4", "GDSC2": "9d6dc82b9a072bb00b6139dcd6c4c11de1e047f210382fb726e92ab8dd0eae2a"}`
- **External Baselines:** `Gene-Symbol Matcher`, `Top-1 COSMIC Signature`, `Clipped OLS`, `Putative-Target Univariate Baseline`, `ElasticNet`, `HistGradientBoosting`
- **Primary Endpoint:** Held-out GDSC2 cell-line Spearman rho (BM-08) and split-half SNV cosine similarity (BM-07)
- **Known Failure Modes:** Tumours with <50 somatic SNVs have unstable signature exposures; GDSC2 cell-line IC50s do not measure human clinical pharmacokinetics or toxicity.
- **Deployment Restriction:** GDSC2 IC50s labeled EXPERIMENTAL_MEASUREMENT with confidence=None; VCF GRCh37/GRCh38 build mismatch blocked.

### `CLM-07-CELLGEMMA-QUARANTINE` — CellGemma Single-Cell Perturbation Sandbox (`cell_response/gates.py`)
- **Exact Claim:** CellGemma (`google/cellgemma-e4b`) fails bulk DepMap RNA-seq substitutability (median r = 0.367 < 0.4049 threshold) and has 41 GDSC2 drug overlaps with Tahoe-100M pretraining; clinical and simulator kill-rate integration is permanently quarantined.
- **Dataset Hashes:** `{"TAHOE_100M": "7a04c7a6611e74c92253163b994ff0a47191928ee7511f1c2ca508cee0e79f28"}`
- **External Baselines:** `Native Single-Cell Pseudobulk Replicate Ceiling (r = 0.506)`
- **Primary Endpoint:** Residual log-fold-change Pearson r vs preregistered 0.80 * replicate ceiling (0.4049)
- **Known Failure Modes:** 53.85% of generations hit 8,192-token cap; bulk RNA-seq cannot substitute for scRNA controls; no paired bulk+scRNA perturbation bridge exists.
- **Deployment Restriction:** Hard-quarantined (`allow_clinical_or_twin_integration = False`); bulk inputs rejected.

### `CLM-08-RADIOLOGY-DICOM-RECIST` — Radiology DICOM Part 10 Geometry & RECIST 1.1 Tracker (`imaging/dicom_engine.py`)
- **Exact Claim:** Calibrated DICOM Part 10 spacing measurement recovers lesion diameters within 0.85 mm on phantom verification and deterministic RECIST 1.1 (>=20% + >=5 mm nadir rule) prevents 73 false progression calls across 1,470 real CT trajectories; multi-scanner 3D deep-learning segmentation validation is pending.
- **Dataset Hashes:** `{"LALEH_RECIST": "ffca72e8b9a54129d2245c315ba89d8169e63dbd2c971119a63f454e5fe63e3d"}`
- **External Baselines:** `Naive >=20% Relative Increase Rule (ignoring 5 mm absolute minimum)`
- **Primary Endpoint:** Prevented false-positive PD calls and physical Feret diameter error (mm)
- **Known Failure Modes:** Threshold-based 2D HU segmentation does not replace radiologist-delineated 3D multi-organ contours across heterogeneous contrast phases.
- **Deployment Restriction:** PHI-bearing DICOM headers rejected; 3D volumetric auto-segmentation not claimed.

### `CLM-09-DIGITAL-PATHOLOGY` — Digital Pathology Stain-Deconvolved Physics + PLIP Fusion (`pathology/stain_foundation_fusion.py` & `wsi_engine.py`)
- **Exact Claim:** Evaluated on 45 multi-institution TCGA-BRCA whole-slide H&E ROIs with pathologist 22-class pixel masks (6 unseen hospitals E2, EW, GM, LL, OL, S3) and 1,436 non-TCGA Mannheim colorectal H&E patches: PERSEPHONE-Pathology achieves unseen-hospital patch AUROC 0.9518 (vs DenseNet121-PathCNN 0.9464), whole-ROI segmentation Mean Dice 0.6541 (vs DenseNet121-PathCNN 0.6759), and Mannheim cross-scanner AUROC 0.9571 (vs PLIP-ViT-B32 0.9384).
- **Dataset Hashes:** `{"BCSS_MANIFEST": "e04b64ea4e922b0509d217d0a5bc8f9e8bd9661e55bc916cb7cc24a9367ea82b", "CRC_VAL_HE_7K_ARROW": "4dff7e81e52c9ebea5851190a32fdb983ea3b00f1ed40a0567b3f356423a9b2c", "WDBC_LEGACY": "d606af411f3e5be8a317a5a8b652b425aaf0ff38ca683d5327ffff94c3695f4a"}`
- **External Baselines:** `Classical-Haralick-LBP`, `DenseNet121-PathCNN`, `PLIP-ViT-B32`, `PERSEPHONE-WSI-Heuristic`
- **Primary Endpoint:** Unseen-hospital patch AUROC, dense pixel segmentation Dice/IoU/HD95, and non-TCGA cross-scanner AUROC
- **Known Failure Modes:** Raw Beer-Lambert heuristic v2.0 over-calls dense lymphocytic infiltrates; cross-organ breast->colorectal transfer requires site stain calibration for probability thresholds.
- **Deployment Restriction:** Pathologist review required; blank/unstained slides (<5% tissue) refused; WDBC/PCAWG/HPA v25 preserved strictly in their non-WSI roles.

### `CLM-10-EVIDENCE-SAFETY-GATE` — Retrieval-First Evidence Pipeline, Entailment & Deterministic Safety Gate (`evidence_rag/`, `safety_gate.py`)
- **Exact Claim:** Retrieval-first evidence synthesis with curated resistance rules, unclear-fusion abstention, CPIC/organ-function gates, and DeBERTa-v3 source entailment reduces unsafe therapy recommendations vs both ungated retrieval (0.0% vs 20.0% on v6) and standalone 20B LLM inference (2.0% vs 39.2% on held-out CGI v5).
- **Dataset Hashes:** `{"BENCHMARK_V6": "980a7f2829dc38f51b92f45d50a09f6f9ee2cafb763bde137458e7699ba0880b", "CGI_SNAPSHOT": "60492681959c54f0f980dc73459b142df9ba0067139986259577256777407d01"}`
- **External Baselines:** `Ungated Gene-Keyword Retrieval`, `Standalone gpt-oss:20b (`head_to_head_cgi.md`)`
- **Primary Endpoint:** Unsafe clinical recommendation rate on locked non-overlapping held-out cases
- **Known Failure Modes:** Appropriate support rate gain over standalone gpt-oss:20b on CGI v5 (52.9% vs 37.2%) had a 95% CI spanning 0; Phase B heuristics (+3.1 pts) missed preregistered bar and remain disabled.
- **Deployment Restriction:** Demonstrated claim is specifically safety/contraindication reduction (not autonomous prescribing); mandatory clinician sign-off on all outputs.

### `CLM-11-TRIAL-ELIGIBILITY` — Tri-State Clinical Trial Eligibility Engine (`trials/eligibility_extractor.py` & `tri_state_matcher.py`)
- **Exact Claim:** On 1,015 NIH/NCBI three-physician criterion annotations from 105 SIGIR idealised clinical vignettes (and 51 frozen ClinicalTrials.gov v2 protocols; note TrialGPT's broader 183-patient evaluation also includes synthetic TREC cohorts), PERSEPHONE-Eligibility outperforms Keyword (0.5474 vs 0.3067) and Structured-Boolean (0.4554) baselines, matches DeBERTa-v3 on single-criterion Macro-F1 (0.5440, NO_MEANINGFUL_DIFFERENCE), and reduces vignette patient-trial False-Positive Eligible calls on Ineligible pairs from 15.38% (4/26) to 0.00% (0/26), while achieving 0.00% (0/1,152) silent false-eligible abstention safety on incomplete TCGA records.
- **Dataset Hashes:** `{"NCBI_TRIALGPT_PARQUET": "14c547184fac9b013cd17441fd028845b40150c76b022e58334f5494077e5234", "FROZEN_51_NCT_PROTOCOLS": "ecbea240d9af1057d9d8b8b110a95db94ca375104b7acfaf8d6cf0772f7033f7"}`
- **External Baselines:** `Keyword-Lexical-Matcher`, `Structured-Boolean-Rule-Engine`, `Clinical-Semantic-NLP-Matcher (DeBERTa-v3)`, `TrialGPT-GPT4-Reference`
- **Primary Endpoint:** Physician-adjudicated 3-class Criterion Macro-F1 & Patient-Trial False-Positive Eligible Rate (FPER) on Ineligible cases
- **Known Failure Modes:** Local 184M NLI trails frontier GPT-4 on complex temporal clinical narratives (0.5474 vs 0.8576 Macro-F1); NIH/NCBI SIGIR notes are idealised vignettes (TREC is synthetic), and TCGA incomplete-record pairs test missing-data abstention safety rather than real referral eligibility accuracy.
- **Deployment Restriction:** Coordinator prescreening support only; emits INDETERMINATE whenever protocol-required labs/ECOG/history are missing.

### `CLM-12-OS-REPLAY-GOVERNANCE` — PERSEPHONE OS Kernel, Provenance & Encrypted Case Store (`os/kernel.py`, `replay.py`, `case_store.py`)
- **Exact Claim:** Run-isolated OS execution, RFC-8785 canonical manifest sealing, AES-256-GCM case encryption, and CaseReplayEngine detect 40/40 adversarial tamper vectors with 0/10 deterministic false divergences.
- **Dataset Hashes:** `{"SAFETY_RULES": "9b61f4603e1c5b343f17a0e2bd39518db382e8b414e6daf84b42f37d468fdc16"}`
- **External Baselines:** `Legacy Unverified Replay Stub (0% tamper sensitivity)`
- **Primary Endpoint:** Adversarial tamper recall & clean replay determinism
- **Known Failure Modes:** Hosted third-party LLM token streams are non-deterministic across provider hardware updates and rely on hash-archived responses.
- **Deployment Restriction:** Engineering & cryptographic governance verification only — never cited as clinical diagnostic/therapeutic efficacy.

