# PERSEPHONE MOSAIC v2 Scientifically Corrected Evaluation Report

- **Generated UTC:** `2026-12-08T07:25:17Z` | **Runtime:** `83.33s`
- **Historical v1 Record Preserved Untouched:** `research/evidence_extensions/mosaic/mosaic_evaluation_results.json`

## 1. Corrected Causal Target-Trial Emulation (`OAK` `Study_4` Verified Arms Only)

- **Verified Arms:** `Study_4_Arm_1` = **Docetaxel** (`N=324`, shrink proxy `0.2438`) vs `Study_4_Arm_2` = **Atezolizumab / MPDL3280A** (`N=376`, shrink proxy `0.1968`). Excluded single-arm `Study_1`/`Study_3`/`Study_5` and unmapped `Study_2`.
- **Doubly-Robust Baseline-Only ITT `AIPW ATE` (Atezolizumab minus Docetaxel in `(0d, 210d]` shrinkage proxy):** `-0.04643` (SE `0.03147`, 95% CI `[-0.10811, 0.01526]`), overlap `100.0%`, `E-value=1.775`, negative control null consistent: `True`.
- **Informative Censoring Sensitivity (Missing Post-t0 Scans: Docetaxel `N=1`, Atezo `N=0`):** Non-responder imputed unadjusted diff `-0.04627`, Manski worst-case bounds `[-0.04935, -0.04627]` (Single best-observed target-lesion >=30% shrinkage proxy only; NOT confirmed overall RECIST 1.1 response.).

## 2. Corrected OAK Early-Kinetics & Mechanistic-Feature Landmark Ablation

- **Scope:** OAK (Study_4) early-kinetics and mechanistic-feature landmark ablation on best observed target-lesion >=30% shrinkage proxy in [t_lm<=75d, 210d]. NOT a full multimodal MOSAIC or confirmed overall RECIST evaluation.
- **Landmark Evaluable (`[t0, t_lm<=75d] -> [t_lm, 210d]`):** `N=674` (`early_dropouts_without_post_landmark_scan=15` disclosed explicitly; nested 5-fold outer CV with inner 4-fold OOF causal CATE).

| Configuration | `OAK` 5-Fold OOF AUROC | `OAK` Brier | 10-Bin ECE |
|---|---:|---:|---:|
| `Config 1: Clinical Baseline (d0 + Arm)` | `0.4870` | `0.1623` | `0.0339` |
| `Config 2: Early Kinetics Specialist` | `0.8600` | `0.0990` | `0.0408` |
| `Config 3: Landmark Kinetics + Nested CATE` | `0.8586` | `0.0980` | `0.0302` |
| `Config 4: Config 3 + Mechanistic Features` | `0.8597` | `0.0975` | `0.0273` |

- **Paired Bootstrap 95% CI (`Config 4 vs Config 3`):** `Delta AUROC = +0.0011` (`CI95 [-0.0007, 0.0037]`), `Delta Brier = -0.0005` (`CI95 [-0.0022, 0.0005]`).
- **Paired Bootstrap 95% CI (`Config 4 vs Config 2`):** `Delta AUROC = -0.0003` (`CI95 [-0.0034, 0.0031]`).
- **Paired Bootstrap 95% CI (`Config 4 vs Config 1`):** `Delta AUROC = +0.3727` (`CI95 [0.3106, 0.4355]`).

## 3. Corrected Bayesian Twin Identifiability Invariant & Split-Conformal Coverage

- **Strict Identifiability Invariant (`PatientSpecificCalibrated ==> Identifiable`):** Internal holdout `True` (`identifiable=100.0%`), External `Shaw_et_al` `True` (`identifiable=66.7%`).
- **Split-Conformal Coverage & Interval Sharpness (quantiles `scale80=5.1769`, `scale95=9.4429` fitted strictly on training split; 4 kinetic params on 1 scalar PSA series):**
  - Internal `Bruchovsky` Holdout (`N=28`): `PI80=84.8%` (width `8.3404`), `PI95=98.9%` (width `15.2131`); Median RMSE `2.2734` vs `LVCF` `1.5828` — **BASELINE_RETAINED (LVCF lower median error)**.
  - External `Shaw` Center (`N=15`): `PI80=91.2%` (width `10.5524`), `PI95=99.3%` (width `19.2479`); Median RMSE `1.3693` vs `LVCF` `1.1182` — **BASELINE_RETAINED (LVCF lower median error)**.

