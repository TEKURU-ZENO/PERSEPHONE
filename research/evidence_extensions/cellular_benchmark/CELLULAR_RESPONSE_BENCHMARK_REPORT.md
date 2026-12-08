# PERSEPHONE Cellular Response Intelligence Benchmark Report (`Tahoe-100M`)

- **Generated UTC:** `2026-12-08T07:36:47Z` | **Runtime:** `242.57s`
- **Epistemic Boundary:** `EXPERIMENTAL_CANCER_MODEL` (`clinical_translation_allowed: False`)
- **Audit Hardening:** Zero `nan_to_num(nan=0.0)` target imputation (exact observed-row masked Ridge & Zo-1); gene panels selected strictly inside each training fold; compound/MoA-clustered bootstrap; frozen dev-trained router evaluated once on untouched held-out drugs.
- **Official `Zo-1` & `CellGemma` Disclosures:** `huggingface.co/dbrilli/zo1` returns HTTP 401 (`GatedRepoError`), so closed-form `Zo1SingleCellOperator` (`arXiv:2612.04139` Sec 4) is evaluated. `google/cellgemma-e4b` is `POTENTIALLY_TRAINING_EXPOSED_IN_TAHOE_100M` (not an independent zero-shot comparison).

## 1. Split 1 — Unseen Perturbation (Drug-Grouped 5-Fold CV on `A549`, `N=374`, `183` drugs)

- **Inside-Fold `>=85%` Gene Counts:** `[15077, 15072, 15064, 15068, 15079]`

| Model | Fold-Macro Pearson $\Delta$ | Pooled Pearson $\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass |
|---|---:|---:|---:|---:|---:|---:|
| `Mean-Shift` | `0.3022` | `—` | `0.0000` | `0.0541` | `0.7466` | `0.3929` |
| `Ridge-ChemMoA` | `0.3498` | `0.3498` | `0.1773` | `0.0818` | `0.7821` | `0.3778` |
| `Zo1SingleCellOperator` | `0.3465` | `0.3465` | `0.1722` | `0.0842` | `0.7789` | `0.3512` |

- **Drug-Clustered Bootstrap (`Zo1 vs Ridge`, Systema Pearson, `N=183` drug clusters):** `-0.0051` (`CI95 [-0.0143, 0.0044]`).

## 2. Split 2 — Unseen MoA / Mechanism (Structure-Only Features, `227` conditions across `22` MoAs)

| Model | Fold-Macro Pearson $\Delta$ | Pooled Pearson $\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass |
|---|---:|---:|---:|---:|---:|---:|
| `Mean-Shift` | `0.2998` | `—` | `0.0000` | `0.0553` | `0.7383` | `0.4030` |
| `Ridge-ChemMoA` | `0.3399` | `0.3400` | `0.1613` | `0.0793` | `0.7684` | `0.3951` |
| `Zo1SingleCellOperator` | `0.3978` | `0.3976` | `0.2812` | `0.1179` | `0.8107` | `0.3288` |

- **MoA-Clustered Bootstrap (`Zo1 vs Ridge`, Systema Pearson, `N=22` MoAs):** `+0.1195` (`CI95 [0.0958, 0.1382]`).

## 3. Split 3 — Unseen Dose Transport (`A549`)

- **Dose Escalation (`0.05, 0.5 -> 5.0 uM`, `N=90`):** `Zo1` Pearson `0.1352` vs `Ridge` `0.1397` vs `Mean-Shift` `0.1679` (Complete-case `12488` genes: `Zo1=0.1322`, `Ridge=0.1539`).
- **Dose De-escalation (`0.5, 5.0 -> 0.05 uM`, `N=181`):** `Zo1` Pearson `0.1582` vs `Ridge` `0.1590`.

## 4. Split 4 — Cross-Cell-Line Zero-Shot Transport (`A549 0.05 uM` -> `COLO 205`, `HT-29`, `SW480`)

| Target Cell Line | `N` | `Mean-Shift` Pearson | `Ridge` Pearson | `Zo1SingleCellOperator` Pearson | `Zo1` Systema |
|---|---:|---:|---:|---:|---:|
| `COLO 205` | `64` | `0.0944` | `0.0953` | `0.0879` | `0.0091` |
| `HT-29` | `64` | `0.0227` | `0.0211` | `0.0197` | `-0.0004` |
| `SW480` | `64` | `0.0675` | `0.0674` | `0.0634` | `-0.0002` |

## 5. Untouched Held-Out Cohort (`N=16` conditions across `12` drugs; Dev=`339`)

| Model | Pearson $\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass | Risk-Cov 50% |
|---|---:|---:|---:|---:|---:|---:|
| `Mean-Shift` | `0.3062` | `0.0000` | `0.0513` | `0.7100` | `0.4128` | `0.3062` |
| `Ridge-ChemMoA` | `0.3216` | `0.0803` | `0.0750` | `0.7212` | `0.3899` | `0.3216` |
| `Zo1SingleCellOperator` | `0.3161` | `0.1103` | `0.0775` | `0.7163` | `0.3601` | `0.2917` |
| `Frozen-Dev-Router-2Way` | `0.3239` | `0.1049` | `0.0775` | `0.7234` | `0.3805` | `0.2944` |
| `Official-CellGemma-E4B-PotentiallyExposed` | `0.0819` | `0.0418` | `0.0000` | `0.5531` | `0.5987` | `0.0819` |
| `DrugGrouped-LODO-Router-3Way` | `0.3200` | `0.1072` | `0.0788` | `0.7181` | `0.3951` | `0.2920` |

- **Frozen Dev-Trained Router Weights (`Zo1 + Ridge`, zero test label access):** `{'CellGemma-E4B': 0.007, 'Zo-1-Operator': 0.4733, 'Linear-Ridge': 0.5197}`
- **Drug-Clustered Bootstrap `FrozenRouter vs Zo1`:** `+0.0078` (`CI95 [0.0008, 0.0138]`)
- **Drug-Clustered Bootstrap `Zo1 vs CellGemma-E4B (PotentiallyExposed)`:** `+0.2342` (`CI95 [0.1961, 0.2661]`)
- **Dev Outer Grouped Router Checks (`Zo1 OOF=0.3452`):** `LODO=0.3545`, `LOMO=0.3544`.
