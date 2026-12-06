# PERSEPHONE MOSAIC Integrated Evaluation & Ablation Report

- **Generated UTC:** `2026-12-06T21:14:17Z` | **Runtime:** `296.71s`
- **Preregistration:** [`mosaic_integrated_programme.md`](../../preregistration/mosaic_integrated_programme.md)

## 1. Integrated 4-Configuration Ablation on Held-Out Phase III `OAK` NSCLC (`N=361`)

| Configuration | Held-Out `OAK` AUROC | `OAK` Brier Score | 10-Bin ECE |
|---|---:|---:|---:|
| `Config 1: Clinical Baseline` | `0.5129` | `0.2400` | `0.0951` |
| `Config 2: Best Specialist (Early Kinetics)` | `0.8241` | `0.1560` | `0.0672` |
| `Config 3: MOSAIC without Mechanistic Twin` | `0.9148` | `0.1005` | `0.0760` |
| **`Config 4: Full MOSAIC`** | **`0.9159`** | **`0.0991`** | **`0.0677`** |

## 2. Bayesian Longitudinal State Estimator (`BayesianStateEstimator`) & Honest Baseline Retention

- **Canadian IAS Prostate Cycle 2 (`N=86`):** Median log-PSA RMSE `2.0837` vs LVCF `1.4592` (win rate `22.1%`), empirical `PI80` coverage `15.3%`, `PI95` coverage `27.3%`; external `Shaw_et_al` (`N=15`) `1.3635` vs `1.1182`.
- **Solid-Tumour CT `OAK` Future Visits (`N=150`):** Bayesian mean relative MAE `5.7657` vs LVCF `0.7535` (`PI95` coverage `85.3%`) — **BASELINE_RETAINED (LVCF remains equal or stronger on solid-tumour CT lesion diameter)**.

## 3. Target-Trial Emulation & Doubly-Robust Causal Engine (`POPLAR` + `OAK` RCT)

- **Atezolizumab vs Docetaxel `AIPW ATE` (RECIST `>=30%` contrast):** `0.03477` (SE `0.03005`, 95% CI `[-0.02412, 0.09366]`), overlap `100.0%`, `E-value=1.556`, negative control null consistent: `True`.
- **Positivity Violation Abstention Gate:** Skewed confounded subsample (`N=430`) -> `status=ABSTAINED_POSITIVITY_VIOLATION` (`abstained=True`).

## 4. `ImmuneConceptBottleneck` (44 Concepts) Across Held-Out TCGA Cohorts (2y PFI)

| Cohort | Test `N` | Clinical (`Age+Stage`) AUROC | `CD274` Only AUROC | `MOSAIC 44-Concept` AUROC | $\Delta$ vs Clinical |
|---|---:|---:|---:|---:|---:|
| `BLCA` | 92 | `0.7138` | `0.5518` | `0.7173` | `+0.0035` |
| `SKCM` | 101 | `0.7375` | `0.5307` | `0.5900` | `-0.1475` |
| `LUAD` | 111 | `0.6214` | `0.4974` | `0.5484` | `-0.0731` |
| `LUSC` | 123 | `0.6789` | `0.4764` | `0.6635` | `-0.0154` |
| `KIRC` | 247 | `0.8820` | `0.6112` | `0.8445` | `-0.0375` |

## 5. `Zo-1` Retrieval-and-Rescale Virtual Cell Comparator (`GDSC2 Rel 8.4`, `EXPERIMENTAL_CANCER_MODEL`)

- **Regime A (Known Drugs, Unseen `COSMIC_ID` Cell Lines, `N=8879`):** `Zo-1` Pearson `r=0.8510` (`RMSE=1.6870`) vs `Ridge-MoBEM` `r=0.8505` (`RMSE=1.6853`), abstain rate `0.0%`.
- **Regime B (Unseen Held-Out Drugs, Known Cell Lines, `N=7151`):** `Zo-1` Pearson `r=-0.2992` (`RMSE=5.2594`) vs `Ridge-MoBEM` `r=-0.3788` (`RMSE=5.2302`), abstain rate `45.9%`.

## 6. Pathology Clustering (`BM-11`) & `STAIR` Hierarchical Protocol Retrieval

- **BM-11 6-Hospital Bootstrap:** Unseen hospital mean `PERSEPHONE-Pathology` vs `Strongest Baseline` AUROC = `0.9777` vs `0.9616` (95% hospital CI `[-0.0028, 0.0412]`), while external Dense Segmentation stays honestly **`BASELINE_RETAINED`** (`DenseNet121` `0.6759` vs `0.6541` Dice). `THREADS` & `PRISM2` weights remain unbundled externally (`WEIGHTS_UNAVAILABLE_EXTERNAL_REFERENCE_ONLY`).
- **STAIR Hierarchical Retriever:** Indexed `1272` structured section nodes across `51` live/verified protocols.

