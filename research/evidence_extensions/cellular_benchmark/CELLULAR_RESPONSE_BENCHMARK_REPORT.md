# PERSEPHONE Cellular Response Intelligence Benchmark Report (`Tahoe-100M`)

- **Generated UTC:** `2026-12-07T15:56:58Z` | **Runtime:** `7890.34s`
- **Epistemic Boundary:** `EXPERIMENTAL_CANCER_MODEL` (`clinical_translation_allowed: False`)
- **Aligned Single-Cell Gene Vocabulary (`>=85%` measured coverage):** `15084` genes
- **Official `Zo-1` Checkpoint Note:** `huggingface.co/dbrilli/zo1` returns HTTP 401 (`GatedRepoError`); evaluated closed-form `Zo1SingleCellOperator` per `arXiv:2612.04139` Section 4.

## 1. Split 1 — Unseen Perturbation (Drug-Grouped 5-Fold CV on `A549`, `N=374`)

| Model | Pearson $\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass | Risk-Cov 50% |
|---|---:|---:|---:|---:|---:|---:|
| `Mean-Shift` | `0.3022` | `0.0000` | `0.0535` | `0.7477` | `0.3934` | `0.3022` |
| `Ridge-ChemMoA` | `0.3490` | `0.1788` | `0.0774` | `0.7833` | `0.3813` | `0.3490` |
| `Zo1SingleCellOperator` | `0.3449` | `0.1706` | `0.0769` | `0.7796` | `0.3550` | `0.3402` |

- **Paired Bootstrap (`Zo1SingleCellOperator vs Ridge`, Systema Pearson):** `-0.0082` (`CI95 [-0.0165, +0.0005]`).

## 2. Split 2 — Unseen MoA / Mechanism (Structure-Only Features, `227` conditions across `22` MoAs)

| Model | Pearson $\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass |
|---|---:|---:|---:|---:|---:|
| `Mean-Shift` | `0.3006` | `0.0000` | `0.0552` | `0.7380` | `0.4028` |
| `Ridge-ChemMoA` | `0.3402` | `0.1696` | `0.0727` | `0.7690` | `0.3980` |
| `Zo1SingleCellOperator` | `0.3968` | `0.2800` | `0.1137` | `0.8099` | `0.3330` |

## 3. Split 3 — Unseen Dose Transport (`A549`)

- **Dose Escalation (`0.05, 0.5 -> 5.0 uM`, `N=90`):** `Zo1` Pearson `0.1139` vs `Ridge` `0.1206` vs `Mean-Shift` `0.1457` (Systema `0.0067` vs Ridge `0.0072`).
- **Dose De-escalation (`0.5, 5.0 -> 0.05 uM`, `N=181`):** `Zo1` Pearson `0.1487` vs `Ridge` `0.1452`.

## 4. Split 4 — Cross-Cell-Line Zero-Shot Transport (`A549 0.05 uM` -> `COLO 205`, `HT-29`, `SW480`)

| Target Cell Line | `N` | `Mean-Shift` Pearson | `Ridge` Pearson | `Zo1SingleCellOperator` Pearson | `Zo1` Systema |
|---|---:|---:|---:|---:|---:|
| `COLO 205` | `64` | `0.0951` | `0.0972` | `0.0901` | `0.0268` |
| `HT-29` | `64` | `0.0194` | `0.0177` | `0.0168` | `0.0222` |
| `SW480` | `64` | `0.0730` | `0.0748` | `0.0707` | `0.0416` |

## 5. Head-to-Head Official `google/cellgemma-e4b` GPU Cohort (`A549`, `N=16`)

| Model | Pearson $\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass | Risk-Cov 50% |
|---|---:|---:|---:|---:|---:|---:|
| `Mean-Shift` | `0.3061` | `0.0000` | `0.0513` | `0.7106` | `0.4127` | `0.3061` |
| `Ridge-ChemMoA` | `0.3204` | `0.0832` | `0.0762` | `0.7228` | `0.3939` | `0.3204` |
| `Zo1SingleCellOperator` | `0.3146` | `0.1112` | `0.0763` | `0.7163` | `0.3640` | `0.2897` |
| `Official-CellGemma-E4B` | `0.0819` | `0.0420` | `0.0000` | `0.5537` | `0.5988` | `0.0819` |
| `AdaptiveCellularResponseRouter` | `0.3186` | `0.1085` | `0.0750` | `0.7163` | `0.4008` | `0.2899` |

- **Router Nested OOF Mean Weights:** `CellGemma-E4B=0.1104`, `Zo-1=0.6025`, `Ridge=0.2871`.
- **Bootstrap `Zo1 vs CellGemma-E4B` (Pearson $\Delta$):** `+0.2327` (`CI95 [0.1885, 0.2746]`).
- **Bootstrap `Router vs Zo1` (Pearson $\Delta$):** `+0.0040` (`CI95 [-0.0028, 0.0103]`).
