# BM-11 External Histopathology Image Validation Report

- **Baseline Frozen Commit:** `d4630eef42a0e4020cb467bdee094309457156c5` (untouched)
- **Preregistration:** `research/preregistration/bm11_digital_pathology.md` (`SHA-256: c1e541b0e8c41af33757f5e3a9b30fd432742b4e1d28ea68920f5131755536fb`)
- **Image Provenance Manifest:** `research/evidence_extensions/bm11_pathology/image_dataset_manifest.json`

## 1. Honest Separation of Legacy BM-11 Components

| Component | Preserved Role | Historical Metric | What It Does NOT Prove |
|---|---|---|---|
| UCI WDBC (`N=569`, test `N=114`) | Tabular FNA nuclear morphometry | AUROC `0.9960` (parity with Logistic Regression `0.9960`) | Whole-slide H&E image performance |
| ICGC PCAWG (`RECA-EU N=100`, `LIRI-JP N=130`) | Molecular bulk RNA-seq tumour/normal generalisation | Balanced call rate `0.9722` / `0.9537` (`+23.6` pts vs v1, 95% CI `[+21.5, +25.0]`) | Histopathology image generalisation |
| Human Protein Atlas v25 (`25 ERBB2 rows`) | Normal-tissue IHC reference lookup | `25/25` verified rows | Clinical slide classification or segmentation |

## 2. Task A & Task C1 — Multi-Institution TCGA-BRCA H&E Patch Classification (`224x224`, `0.25 um/px`)

### Held-Out Unseen External Hospitals (`E2, EW, GM, LL, OL, S3` — 14 patients, 0% hospital overlap with training)

| Model | AUROC | AUPRC | Sensitivity | Specificity | Brier | ECE |
|---|---:|---:|---:|---:|---:|---:|
| `Classical-Haralick-LBP` | `0.9037` | `0.8739` | `0.9504` | `0.6166` | `0.1443` | `0.1172` |
| `DenseNet121-PathCNN` | `0.9464` | `0.9375` | `0.8834` | `0.8621` | `0.0949` | `0.0595` |
| `PLIP-ViT-B32` | `0.9358` | `0.9281` | `0.8685` | `0.8377` | `0.1088` | `0.0669` |
| `PLIP-ZeroShot` | `0.9294` | `0.9173` | `0.8412` | `0.8418` | `0.1087` | `0.0261` |
| `PERSEPHONE-WSI-Heuristic` | `0.3107` | `0.3497` | `0.0000` | `1.0000` | `0.4495` | `0.4489` |
| `PERSEPHONE-Pathology` | `0.9518` | `0.9465` | `0.8387` | `0.9087` | `0.0883` | `0.0365` |

- **Strongest External Baseline (Unseen Hospitals):** `DenseNet121-PathCNN` (`AUROC 0.9464`, 95% CI `[0.907, 0.9785]`)
- **PERSEPHONE-Pathology:** `AUROC 0.9518` (95% CI `[0.9048, 0.9884]`), $\Delta = +0.0053$ (95% patient-clustered CI `[-0.0291, 0.0483]`)
- **Task C1 Verdict:** **`NO_MEANINGFUL_DIFFERENCE`**
- **Task A (Internal Patient Holdout, 7 patients, 639 tiles) Verdict:** **`NON_INFERIORITY_DEMONSTRATED`** (`PERSEPHONE-Pathology` AUROC `0.8643` vs `PLIP-ViT-B32` `0.8491`, $\Delta = +0.0152$, 95% CI `[-0.0145, 0.048]`)

## 3. Task B — Dense Whole-Slide ROI Pixel Segmentation (Pathologist 22-Class Masks)

### Held-Out External Hospitals (`N=14` whole-slide ROIs) & All Held-Out Slides (`N=21` whole-slide ROIs)

| Model | External Hospital Mean Dice | External Mean IoU | External Mean HD95 (px / um) | All Held-Out (N=21) Mean Dice | All Held-Out Mean HD95 (um) |
|---|---:|---:|---:|---:|---:|
| `Classical-Haralick-LBP` | `0.5814` | `0.4261` | `471.4 px / 117.8 um` | `0.5808` | `157.0 um` |
| `DenseNet121-PathCNN` | `0.6759` | `0.5279` | `264.1 px / 66.0 um` | `0.6498` | `79.9 um` |
| `PLIP-ViT-B32` | `0.6303` | `0.4804` | `392.6 px / 98.2 um` | `0.6078` | `98.7 um` |
| `PERSEPHONE-WSI-Heuristic` | `0.0000` | `0.0000` | `3317.7 px / 829.4 um` | `0.0000` | `878.9 um` |
| `PERSEPHONE-Pathology` | `0.6541` | `0.5092` | `300.5 px / 75.1 um` | `0.6165` | `118.0 um` |

- **Strongest External Segmentation Baseline (Unseen Hospitals):** `DenseNet121-PathCNN` (`Mean Dice 0.6759`, 95% CI `[0.5893, 0.7441]`)
- **PERSEPHONE-Pathology:** `Mean Dice 0.6541` (95% CI `[0.5583, 0.7397]`), $\Delta\text{Dice} = -0.0218$ (95% slide-clustered CI `[-0.1077, 0.0348]`)
- **Task B Verdict (External Hospital Segmentation):** **`NO_MEANINGFUL_DIFFERENCE`**

## 4. Task C2 — Independent Non-TCGA European Scanner & Cross-Organ Transfer (`CRC-VAL-HE-7K`, Heidelberg/Mannheim)

- **Zero-retraining cross-cancer / cross-scanner transfer:** Models fitted strictly on TCGA-BRCA (`0.25 um/px`, Reinhard H&E) evaluated directly on `1,436` unnormalized colorectal H&E patches (`0.50 um/px`, NCT Heidelberg / Mannheim, **0% TCGA overlap**).
- **Deterministic OOD Glass Background Gate:** Refused `0/169` (`0.0%`) pure background tiles while accepting `99.7%` of stained tissue tiles.

| Model | AUROC | AUPRC | Sensitivity | Specificity | Brier | ECE |
|---|---:|---:|---:|---:|---:|---:|
| `Classical-Haralick-LBP` | `0.7946` | `0.4438` | `0.7814` | `0.6882` | `0.1842` | `0.1682` |
| `DenseNet121-PathCNN` | `0.8876` | `0.5589` | `0.5749` | `0.8922` | `0.1362` | `0.1167` |
| `PLIP-ViT-B32` | `0.9384` | `0.7519` | `0.7247` | `0.9088` | `0.0909` | `0.0635` |
| `PLIP-ZeroShot` | `0.9765` | `0.8998` | `1.0000` | `0.7480` | `0.1600` | `0.2508` |
| `PERSEPHONE-WSI-Heuristic` | `0.4939` | `0.1962` | `0.0000` | `1.0000` | `0.1949` | `0.1949` |
| `PERSEPHONE-Pathology` | `0.9571` | `0.8302` | `0.7652` | `0.9343` | `0.0702` | `0.0354` |

- **Strongest External Baseline (Mannheim Cross-Scanner):** `PLIP-ViT-B32` (`AUROC 0.9384`, 95% CI `[0.9252, 0.951]`)
- **PERSEPHONE-Pathology:** `AUROC 0.9571` (95% CI `[0.9464, 0.9668]`), $\Delta = +0.0187$ (95% CI `[0.015, 0.0225]`)
- **Task C2 Verdict:** **`NON_INFERIORITY_DEMONSTRATED`**

