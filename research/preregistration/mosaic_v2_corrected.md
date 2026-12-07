# Preregistration Amendment: PERSEPHONE MOSAIC v2 Scientific Corrections

- **Preservation Guarantee:** Original `research/evidence_extensions/mosaic/mosaic_evaluation_results.json` (`v1`) is preserved untouched as an immutable historical record.
- **Amending Scope:** Fixes five methodological errors identified in post-merge audit:
  1. **OAK Early-Kinetics & Mechanistic-Feature Ablation (Reframed & De-Biased):**
     - Strictly labelled *"Early-Kinetics & Mechanistic-Feature Ablation on Best Observed Target-Lesion >=30% Shrinkage Proxy"*, not full multimodal MOSAIC or RECIST overall response.
     - Replaces `len >= 5` future survivorship filtering with a fixed landmark inclusion rule (`baseline t0` + early scan `14 <= t_lm <= 70d`, endpoint assessed in `[t_lm, 210d]`) and reports early-censoring/dropout rates explicitly.
     - Computes **1,000-replicate paired patient bootstrap 95% CIs** for every pairwise delta (`Config 4 vs Config 3`, `vs Config 2`, `vs Config 1`).
  2. **Corrected Study-Specific Causal Treatment Assignment (`OAK` Only) & Nested OOF Stacking:**
     - Suspends cross-study `Arm_1` vs `Arm_2` pooling (`Study_1` FIR, `Study_3` BIRCH, `Study_5` IMvigor210 are single-arm atezolizumab subgroups).
     - Restricts causal Atezolizumab vs Docetaxel `AIPW ATE` strictly to verified `Study_4` (`OAK`) arms: `Study_4_Arm_1 -> Docetaxel (A=0)` and `Study_4_Arm_2 -> Atezolizumab / MPDL3280A (A=1)`.
     - Eliminates in-sample CATE leakage via strictly nested out-of-fold cross-fitting.
  3. **Bayesian State Estimator Identifiability Invariant & Split-Conformal Calibration:**
     - Enforces `patient_specific_calibrated == (identifiable and calibrated_predictive_uncertainty)` (`UNIDENTIFIABLE_ABSTAINED` when Fisher gate fails).
     - Fits split-conformal empirical `80%`/`95%` residual quantiles on training fold only (`Bruchovsky_et_al`), evaluating held-out empirical coverage honestly (`LVCF` retained if lower RMSE/MAE).
  4. **Immune Feature Semantics Separation:**
     - Keeps AJCC `clinical_stage` separate from millimeter `baseline_tumour_burden_mm`; relabels TCGA 2y PFI strictly as untreated prognostic exploration (not ICI response; official `COMPASS` weights unbundled).
  5. **Assay Baseline Relabelling:**
     - Relabels GDSC2 `LN_IC50` retrieval strictly as `GDSC2_Assay_Response_Retrieval_Baseline` (`EXPERIMENTAL_CANCER_MODEL`), completely separated from single-cell `CellGemma-E4B` vs `Zo-1` benchmarks.
