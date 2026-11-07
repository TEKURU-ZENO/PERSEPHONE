# PERSEPHONE Per-Cancer Specialists: Validation Report

- **Generated (UTC):** `2026-11-02T09:28:19.385354+00:00`
- **Git commit:** `b4a8b52fa22e422270133b4fb41fcf13d2502c44` (working tree may contain uncommitted changes)
- **Command:** `python scripts/train_cancer_specialists.py --seed 42`
- **Data files:** 122 pinned by SHA-256 in `genomic_manifest.json`. OncoKB list SHA-256 `f82bd9a74f0952e179b50d0bc64facf75ac6e1daf25026e858b2abc9151e5127` (live list, recorded here rather than pinned).

> Research use only. These models are not diagnostic devices or treatment recommendations. Gene lists are hypotheses, not target recommendations.

## 1. Summary

- Specialists built: **33 of 33** cancer types.
- Tumor vs normal models: **16**. The other 17 types have too few normal samples and were refused.
- Outcome models trained: **24**. The other 9 types have too few events and were refused.
- Outcome models that beat clinical variables after correcting for testing all cancers (FDR < 0.05): **7** (ACC, BRCA, CESC, HNSC, KIRC, KIRP, LGG).
- Outcome models actually used, by the per-cancer rule: **8** (ACC, BRCA, CESC, HNSC, KIRC, KIRP, LGG, PRAD). Any used model missing from the corrected list above is weaker evidence.
- Established cancer genes recovered: **34 of 36**. Long passenger genes flagged: **3 of 264** possible, compared with 188 using mutation frequency alone.

## 2. Tumor vs Normal Tissue

Validation holds out whole tissue source sites where possible. Thresholds are set inside each training fold. "Normal" is tissue next to a tumor in a cancer patient, not tissue from a healthy person, except where the Normals column says GTEx. GTEx models use healthy donors from a different study, held out by donor, and part of their AUROC may reflect that difference. Their real test is in `gtex_benchmark_metrics.json` and the external report.

| Cancer | Normals | Tumor / normal | Validation | AUROC (95% CI) | Atlas panel | Best single gene | Decided | Missed tumors | False tumor calls | Stage I AUROC (N) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BLCA | TCGA | 407 / 19 | sites | 0.9972 (0.993-1.000) | 0.9984 | 0.9785 (C16orf89) | 99.1% | 7 | 1 | - (2) |
| BRCA | TCGA | 1097 / 114 | sites | 0.9989 (0.997-1.000) | 0.9989 | 0.9885 (FIGF) | 99.8% | 9 | 2 | 1.000 (182) |
| COAD | TCGA | 286 / 41 | sites | 1.0000 (1.000-1.000) | 1.0000 | 0.9999 (BEST4) | 100.0% | 0 | 0 | 1.000 (45) |
| ESCA | TCGA | 184 / 11 | sites | 0.9708 (0.945-0.990) | 0.9704 | 0.9051 (NEK2) | 96.9% | 2 | 8 | 0.909 (18) |
| HNSC | TCGA | 520 / 44 | sites | 0.9938 (0.987-0.999) | 0.9949 | 0.8822 (GLT25D1) | 90.1% | 11 | 0 | 0.981 (27) |
| KICH | TCGA | 66 / 25 | patients | 1.0000 (1.000-1.000) | 1.0000 | 1.0000 (ABCA4) | 100.0% | 0 | 0 | 1.000 (21) |
| KIRC | TCGA | 533 / 72 | sites | 0.9928 (0.976-1.000) | 0.9910 | 0.9880 (GPC5) | 78.5% | 8 | 1 | 0.992 (267) |
| KIRP | TCGA | 290 / 32 | sites | 1.0000 (1.000-1.000) | 1.0000 | 0.9995 (UMOD) | 100.0% | 0 | 0 | 1.000 (179) |
| LIHC | TCGA | 371 / 50 | sites | 0.9985 (0.996-1.000) | 0.9982 | 0.9908 (ANGPTL6) | 100.0% | 5 | 0 | 0.998 (171) |
| LUAD | TCGA | 515 / 59 | sites | 0.9998 (0.999-1.000) | 0.9995 | 0.9983 (STX11) | 100.0% | 4 | 0 | 1.000 (275) |
| LUSC | TCGA | 502 / 51 | sites | 0.9990 (0.997-1.000) | 0.9989 | 0.9920 (TGFBR2) | 100.0% | 3 | 0 | 0.998 (244) |
| PRAD | TCGA | 497 / 52 | sites | 0.9609 (0.923-0.986) | 0.9649 | 0.9254 (EPHA10) | 43.4% | 4 | 1 | - (0) |
| READ | TCGA | 94 / 10 | sites | 1.0000 (1.000-1.000) | 1.0000 | 0.9947 (ABCA8) | 100.0% | 1 | 0 | 1.000 (12) |
| STAD | TCGA | 415 / 35 | sites | 0.9982 (0.995-1.000) | 0.9974 | 0.9835 (ESM1) | 88.0% | 6 | 0 | 0.999 (57) |
| THCA | TCGA | 505 / 59 | sites | 0.9908 (0.969-1.000) | 0.9913 | 0.9799 (GABRB2) | 80.7% | 6 | 1 | 0.990 (284) |
| UCEC | TCGA | 176 / 24 | sites | 0.9962 (0.990-1.000) | 0.9960 | 0.9626 (NDN) | 99.0% | 3 | 4 | 0.994 (97) |

Validated on held-out sites: 15 of 16.

**Refused:** ACC (Only 0 normal tissue samples are available); CESC (Only 3 normal tissue samples are available); CHOL (Only 9 normal tissue samples are available); DLBC (Only 0 normal tissue samples are available); GBM (Only 5 normal tissue samples are available); LAML (Only 0 normal tissue samples are available); LGG (Only 0 normal tissue samples are available); MESO (Only 0 normal tissue samples are available); OV (Only 0 normal tissue samples are available); PAAD (Only 4 normal tissue samples are available); PCPG (Only 3 normal tissue samples are available); SARC (Only 2 normal tissue samples are available); SKCM (Only 1 normal tissue samples are available); TGCT (Only 0 normal tissue samples are available); THYM (Only 2 normal tissue samples are available); UCS (Only 0 normal tissue samples are available); UVM (Only 0 normal tissue samples are available)

### Could GTEx Healthy Tissue Fill the Gaps?

To test this, cancers that have real TCGA normals were trained using GTEx normals only, then scored on the real normals they never saw. The rule, fixed before the run, required a median of at least 90% of real normals called normal and 90% of tumors called tumor.

**Result: failed.** Median real normals called normal: 10.0%. Median tumors called tumor: 100.0%. No GTEx model is used, so cancers without enough TCGA normals remain refused.

| Cancer | GTEx normals | AUROC against GTEx | Tumors called tumor | Real normals | Real normals called normal | Real normals called tumor |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BRCA | 179 | 1.0000 | 100.0% | 114 | 24.6% | 75.4% |
| COAD | 308 | 1.0000 | 99.7% | 41 | 65.9% | 34.1% |
| ESCA | 273 | 1.0000 | 100.0% | 11 | 0.0% | 100.0% |
| KIRC | 28 | 1.0000 | 100.0% | 72 | 58.3% | 41.7% |
| KIRP | 28 | 1.0000 | 100.0% | 32 | 87.5% | 12.5% |
| LIHC | 110 | 1.0000 | 99.5% | 50 | 0.0% | 100.0% |
| LUAD | 288 | 1.0000 | 100.0% | 59 | 1.7% | 98.3% |
| LUSC | 288 | 1.0000 | 99.8% | 51 | 68.6% | 31.4% |
| PRAD | 100 | 1.0000 | 100.0% | 52 | 5.8% | 94.2% |
| READ | 141 | 1.0000 | 100.0% | 10 | 10.0% | 90.0% |
| STAD | 175 | 1.0000 | 100.0% | 35 | 2.9% | 97.1% |
| THCA | 279 | 0.9980 | 100.0% | 59 | 0.0% | 100.0% |
| UCEC | 78 | 1.0000 | 100.0% | 24 | 58.3% | 41.7% |

Near-perfect AUROC against GTEx alongside these failures suggests the models mostly separate the two studies. Normal tissue next to a tumor may also truly differ from healthy tissue. This benchmark cannot separate those causes, and either one rules out these models. It tested this one approach, a per-gene conversion on a single sample, and does not show that no correction could work.

## 3. Outcome Risk Compared With Clinical Variables

Harrell's C on held-out data (0.5 is chance). The specialist picks its features inside each training fold. It is used only when the 95% CI of its gain over clinical variables excludes zero; otherwise that cancer uses the clinical model.

| Cancer | Endpoint | Patients / events | Clinical inputs | Clinical C | Atlas panel C | Transcriptome C | With mutations C | Specialist C | Gain (95% CI) | FDR | Validation | Used |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| ACC | PFI | 79 / 41 | age, stage | 0.653 | 0.780 | 0.759 | 0.735 | 0.768 | +0.115 (+0.023, +0.201) | 0.032 | patients | atlas_panel |
| BLCA | PFI | 406 / 174 | age, stage | 0.658 | 0.673 | 0.665 | 0.666 | 0.670 | +0.012 (-0.016, +0.042) | 0.271 | sites | clinical |
| BRCA | PFI | 1081 / 145 | age, stage | 0.652 | 0.683 | 0.678 | 0.674 | 0.682 | +0.029 (+0.006, +0.055) | 0.034 | sites | atlas_panel |
| CESC | PFI | 290 / 70 | age, stage, grade | 0.551 | 0.685 | 0.672 | 0.627 | 0.670 | +0.119 (+0.046, +0.194) | 0.032 | sites | transcriptome |
| COAD | PFI | 278 / 81 | age, stage | 0.687 | 0.678 | 0.681 | 0.678 | 0.682 | -0.006 (-0.030, +0.014) | 0.764 | sites | clinical |
| ESCA | PFI | 184 / 87 | age, stage, grade | 0.638 | 0.644 | 0.634 | 0.638 | 0.637 | -0.001 (-0.029, +0.025) | 0.630 | sites | clinical |
| GBM | PFI | 153 / 120 | age | 0.564 | 0.549 | 0.571 | 0.573 | 0.551 | -0.013 (-0.110, +0.082) | 0.671 | sites | clinical |
| HNSC | PFI | 519 / 197 | age, stage, grade | 0.557 | 0.633 | 0.619 | 0.597 | 0.633 | +0.076 (+0.031, +0.121) | 0.032 | sites | atlas_panel |
| KIRC | PFI | 529 / 159 | age, stage, grade | 0.799 | 0.809 | 0.799 | 0.803 | 0.813 | +0.014 (+0.002, +0.026) | 0.032 | sites | atlas_panel |
| KIRP | PFI | 285 / 56 | age, stage | 0.750 | 0.835 | 0.837 | 0.831 | 0.830 | +0.080 (+0.020, +0.144) | 0.032 | sites | transcriptome |
| LAML | OS | 149 / 92 | age | 0.656 | 0.645 | 0.657 | 0.645 | 0.659 | +0.003 (-0.052, +0.051) | 0.560 | patients | clinical |
| LGG | PFI | 511 / 192 | age, grade | 0.626 | 0.713 | 0.697 | 0.685 | 0.713 | +0.087 (+0.049, +0.127) | 0.032 | sites | atlas_panel |
| LIHC | PFI | 366 / 180 | age, stage, grade | 0.630 | 0.605 | 0.606 | 0.573 | 0.607 | -0.023 (-0.058, +0.014) | 0.872 | sites | clinical |
| LUAD | PFI | 502 / 206 | age, stage | 0.596 | 0.609 | 0.614 | 0.629 | 0.610 | +0.014 (-0.013, +0.042) | 0.260 | sites | clinical |
| LUSC | PFI | 495 / 146 | age, stage | 0.611 | 0.644 | 0.634 | 0.636 | 0.639 | +0.028 (-0.008, +0.065) | 0.192 | sites | clinical |
| MESO | PFI | 83 / 59 | age, stage | 0.566 | 0.615 | 0.649 | 0.638 | 0.599 | +0.033 (-0.093, +0.156) | 0.473 | sites | clinical |
| OV | PFI | 303 / 210 | age, stage, grade | 0.565 | 0.545 | 0.532 | 0.536 | 0.547 | -0.018 (-0.053, +0.015) | 0.872 | sites | clinical |
| PAAD | PFI | 177 / 104 | age, stage, grade | 0.580 | 0.585 | 0.606 | 0.587 | 0.596 | +0.016 (-0.048, +0.077) | 0.473 | sites | clinical |
| PRAD | PFI | 497 / 93 | age, gleason | 0.687 | 0.716 | 0.726 | 0.712 | 0.720 | +0.033 (+0.001, +0.063) | 0.072 | sites | transcriptome |
| SARC | PFI | 259 / 138 | age | 0.476 | 0.539 | 0.536 | 0.558 | 0.527 | +0.050 (-0.036, +0.137) | 0.251 | sites | clinical |
| SKCM | PFI | 449 / 302 | age, stage | 0.638 | 0.650 | 0.645 | 0.639 | 0.648 | +0.010 (-0.005, +0.028) | 0.251 | sites | clinical |
| STAD | PFI | 391 / 134 | age, stage, grade | 0.563 | 0.611 | 0.591 | 0.570 | 0.594 | +0.031 (-0.016, +0.079) | 0.251 | sites | clinical |
| THCA | PFI | 504 / 52 | age, stage | 0.587 | 0.620 | 0.615 | 0.613 | 0.611 | +0.024 (-0.021, +0.071) | 0.251 | sites | clinical |
| UCEC | PFI | 174 / 43 | age, stage, grade | 0.659 | 0.679 | 0.690 | 0.690 | 0.673 | +0.014 (-0.062, +0.077) | 0.492 | sites | clinical |

**Refused:** CHOL (20 events); DLBC (12 events); KICH (11 events); PCPG (20 events); READ (19 events); TGCT (35 events); THYM (21 events); UCS (37 events); UVM (29 events)

## 4. Genome-Wide Gene Tables

Each cancer has a table of every gene with mutation, copy number, tumor vs normal expression, outcome association and Atlas annotation. A mutation counts as evidence only if the gene has more protein-changing mutations than its silent mutations predict. A copy change counts only for a gene with a matching OncoKB role whose expression tracks its copy number.

| Cancer | Genes | Mutation samples | Known driver candidates | Top candidates | Other selected genes | Surface candidates | Top surface candidates (fewest vital tissues first) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| ACC | 27423 | 92 | 6 | CTNNB1, ZNRF3, RB1, MTAP, CDK4, BRD9 | 0 | 0 | - |
| BLCA | 27662 | 411 | 33 | TP53, KMT2D, KDM6A, ARID1A, PIK3CA, RB1 | 0 | 58 | CA9, MMP13, MELK, RRM2, ABCA12 |
| BRCA | 27639 | 791 | 22 | PIK3CA, TP53, CDH1, GATA3, KMT2C, MAP3K1 | 0 | 113 | MMP13, GJB2, MELK, RRM2, GABRD |
| CESC | 27669 | 289 | 18 | PIK3CA, KMT2C, FBXW7, EP300, PTEN, KRAS | 1 | 0 | - |
| CHOL | 27379 | 36 | 18 | IDH1, CDKN2A, UBR5, RIT1, WWP1, ARNT | 0 | 0 | - |
| COAD | 27687 | 288 | 15 | APC, TP53, KRAS, PIK3CA, SOX9, SMAD4 | 0 | 114 | CA9, MMP3, HTR1D, SLC4A11, SLC6A20 |
| DLBC | 27452 | 37 | 9 | PIM1, MYD88, CD79B, CD58, XPO1, PTEN | 0 | 0 | - |
| ESCA | 27557 | 184 | 30 | TP53, PIK3CA, CDKN2A, SMAD4, ERBB2, PHLPP1 | 0 | 18 | PCSK9, CTLA4, GABRD, FZD2, ANGPT2 |
| GBM | 27557 | 310 | 15 | PTEN, TP53, EGFR, PIK3CA, NF1, PIK3R1 | 0 | 0 | - |
| HNSC | 27633 | 507 | 20 | TP53, FAT1, CDKN2A, PIK3CA, NOTCH1, KMT2D | 0 | 148 | CA9, MMP13, MMP3, CNGB1, GAST |
| KICH | 27377 | 66 | 1 | TP53 | 0 | 116 | KLK4, KLK3, HCN2, ELOVL4, PRSS1 |
| KIRC | 27478 | 368 | 3 | VHL, PBRM1, SETD2 | 0 | 232 | CA9, SLC6A3, GABRD, GRIK3, CP |
| KIRP | 27460 | 281 | 0 | - | 0 | 120 | ABCA12, HAMP, CA9, MELK, PLA2G7 |
| LAML | 27468 | 197 | 10 | FLT3, NPM1, DNMT3A, IDH2, IDH1, RUNX1 | 0 | 0 | - |
| LGG | 27508 | 510 | 11 | IDH1, TP53, ATRX, CIC, FUBP1, PIK3CA | 0 | 0 | - |
| LIHC | 27558 | 363 | 14 | TP53, CTNNB1, ALB, RB1, LZTR1, WRN | 0 | 98 | GABRD, MELK, SLC7A11, COX4I2, RRM2 |
| LUAD | 27690 | 513 | 17 | TP53, KRAS, KEAP1, STK11, EGFR, BRAF | 1 | 147 | CA9, ABCA12, MMP13, HTR3A, GJB2 |
| LUSC | 27691 | 480 | 21 | TP53, KMT2D, NFE2L2, CDKN2A, PIK3CA, PTEN | 0 | 176 | ABCA12, CA9, GJB2, GABRA3, MMP13 |
| MESO | 27398 | 81 | 7 | BAP1, CDKN2A, CDKN2B, DDX5, MSI2, MTAP | 0 | 0 | - |
| OV | 27397 | 64 | 54 | TP53, DNM2, TYK2, RPTOR, RB1, SETDB1 | 0 | 0 | - |
| PAAD | 27484 | 177 | 7 | KRAS, TP53, SMAD4, CDKN2A, GNAS, ESCO1 | 0 | 0 | - |
| PCPG | 27374 | 179 | 3 | HRAS, EPAS1, RET | 0 | 0 | - |
| PRAD | 27485 | 495 | 11 | TP53, SPOP, PTEN, RYBP, CDH1, DIS3 | 0 | 61 | SLC45A2, ATP8A2, CACNA1D, TRPM8, COL2A1 |
| READ | 27487 | 89 | 11 | APC, TP53, KRAS, NRAS, SMAD4, PIK3CA | 0 | 128 | CEL, MMP3, CA9, SLC4A11, MMP13 |
| SARC | 27505 | 236 | 21 | TP53, ATRX, PTEN, MDM2, FRS2, FZR1 | 0 | 0 | - |
| SKCM | 27727 | 466 | 14 | BRAF, NRAS, CDKN2A, TP53, PTEN, PPP6C | 10 | 0 | - |
| STAD | 27680 | 439 | 16 | TP53, ARID1A, PIK3CA, SMAD4, KRAS, ACVR2A | 0 | 123 | MMP3, GABRD, PLA2G7, NPSR1, TMPRSS3 |
| TGCT | 27379 | 128 | 4 | KIT, KRAS, LZTR1, NRAS | 0 | 0 | - |
| THCA | 27402 | 491 | 3 | BRAF, NRAS, HRAS | 0 | 133 | GABRB2, TMPRSS6, GJB3, KCNQ3, REN |
| THYM | 27383 | 122 | 2 | GTF2I, HRAS | 0 | 0 | - |
| UCEC | 27941 | 447 | 41 | PTEN, PIK3CA, TP53, ARID1A, PIK3R1, CTNNB1 | 0 | 163 | MELK, RRM2, CA9, ST14, F12 |
| UCS | 27408 | 57 | 47 | TP53, FBXW7, PIK3CA, PPP2R1A, KRAS, RB1 | 0 | 0 | - |
| UVM | 27374 | 80 | 14 | GNAQ, GNA11, SF3B1, CYSLTR2, ARID1B, BRD2 | 0 | 0 | - |

Established pairs not flagged: CDH1 in STAD, MET in KIRP.

**Rules added after a first look:** the first run missed FGFR3 and KIT among others, so a recurrent-residue rule was added, and it found LAML had no mutation data, so a LAML source was added. The established-gene count above is therefore not an untouched test. The long passenger genes remained a check on that change.

## 5. Giving a Specialist the Wrong Cancer

A cancer type model across all 33 types checks each sample. A specialist refuses when its own type gets under 5% probability. This gate was added because the first version, which only checked similarity to training tissue, refused as few as 2% of other cancers for some specialists. Results are on held-out data.

- Top-choice accuracy: **93.9%** on 10378 samples (balanced across cancers: 90.5%).

| Specialist | Validation | Samples | Correct top choice | Own samples refused | Other cancers accepted | Most accepted other cancers |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| ACC | patients | 79 | 94.9% | 3.8% | 0.1% | PCPG: 2%, SARC: 0%, LIHC: 0% |
| BLCA | sites | 426 | 94.1% | 0.9% | 2.1% | DLBC: 10%, CESC: 9%, UCS: 9% |
| BRCA | sites | 1211 | 99.3% | 0.2% | 0.9% | UCS: 9%, SARC: 5%, CHOL: 4% |
| CESC | sites | 306 | 91.5% | 3.9% | 1.8% | UCEC: 34%, UCS: 21%, HNSC: 7% |
| CHOL | patients | 45 | 57.8% | 13.3% | 0.7% | LIHC: 14%, PAAD: 6%, ACC: 1% |
| COAD | sites | 327 | 89.3% | 0.3% | 1.4% | READ: 100%, CHOL: 4%, PAAD: 4% |
| DLBC | sites | 48 | 100.0% | 0.0% | 0.1% | CHOL: 2%, THYM: 1%, SKCM: 1% |
| ESCA | sites | 195 | 67.7% | 5.6% | 2.1% | STAD: 42%, HNSC: 1%, LUSC: 1% |
| GBM | sites | 159 | 89.3% | 3.8% | 0.9% | LGG: 16%, SARC: 1%, OV: 1% |
| HNSC | sites | 564 | 94.1% | 0.9% | 2.2% | CESC: 16%, LUSC: 13%, ESCA: 11% |
| KICH | patients | 91 | 86.8% | 1.1% | 0.9% | KIRP: 11%, KIRC: 8%, SARC: 2% |
| KIRC | sites | 605 | 94.7% | 1.5% | 1.8% | KICH: 54%, KIRP: 27%, ACC: 3% |
| KIRP | sites | 322 | 87.0% | 3.1% | 1.7% | KICH: 34%, KIRC: 16%, CHOL: 4% |
| LAML | patients | 173 | 100.0% | 0.0% | 0.0% | ACC: 0%, BLCA: 0%, BRCA: 0% |
| LGG | sites | 516 | 98.3% | 0.2% | 0.8% | GBM: 42%, KICH: 1%, SARC: 1% |
| LIHC | sites | 421 | 97.1% | 1.0% | 0.6% | CHOL: 80%, ACC: 3%, SARC: 2% |
| LUAD | sites | 574 | 93.4% | 1.4% | 2.0% | LUSC: 24%, UCS: 7%, PAAD: 6% |
| LUSC | sites | 553 | 88.6% | 2.0% | 3.7% | LUAD: 34%, HNSC: 12%, BLCA: 9% |
| MESO | sites | 87 | 94.3% | 2.3% | 0.1% | ACC: 1%, SARC: 1%, BLCA: 1% |
| OV | sites | 304 | 99.7% | 0.0% | 0.1% | UCEC: 4%, UCS: 2%, STAD: 0% |
| PAAD | sites | 182 | 96.2% | 1.1% | 0.3% | CHOL: 16%, COAD: 1%, LUAD: 1% |
| PCPG | sites | 182 | 98.4% | 0.0% | 0.1% | ACC: 6%, PAAD: 2%, UCEC: 0% |
| PRAD | sites | 549 | 100.0% | 0.0% | 0.0% | BLCA: 0%, ACC: 0%, BRCA: 0% |
| READ | sites | 104 | 27.9% | 7.7% | 2.5% | COAD: 75%, CHOL: 2%, PAAD: 1% |
| SARC | sites | 261 | 94.6% | 1.1% | 1.1% | UCS: 30%, MESO: 8%, UCEC: 6% |
| SKCM | sites | 471 | 97.5% | 1.1% | 0.8% | UVM: 19%, SARC: 7%, CHOL: 4% |
| STAD | sites | 450 | 88.4% | 2.4% | 1.5% | ESCA: 60%, COAD: 3%, OV: 3% |
| TGCT | patients | 150 | 100.0% | 0.0% | 0.0% | UCS: 2%, THYM: 1%, HNSC: 0% |
| THCA | sites | 564 | 100.0% | 0.0% | 0.0% | LGG: 0%, PRAD: 0%, ACC: 0% |
| THYM | sites | 122 | 99.2% | 0.0% | 0.0% | LUSC: 0%, SKCM: 0%, ACC: 0% |
| UCEC | sites | 200 | 95.0% | 2.0% | 0.6% | UCS: 37%, CESC: 6%, CHOL: 2% |
| UCS | sites | 57 | 71.9% | 3.5% | 0.7% | UCEC: 16%, SARC: 4%, CESC: 1% |
| UVM | sites | 80 | 98.8% | 0.0% | 0.0% | SKCM: 1%, ACC: 0%, BLCA: 0% |

## 6. Limitations

1. **This report is TCGA only.** Held-out sites are stricter than held-out patients, but TCGA RNA-seq came mostly from one centre and one pipeline. Results on other labs' data are in `external_validation_report.md` and are much weaker, and the first run, in `external_validation_locked_v1_report.md`, is the untouched test.
1b. **Gene set changed after seeing external results.** Models use only genes that agree across RNA-seq pipelines. Agreement was measured on TCGA samples alone, but the change was prompted by the first external run.
2. **Tumor vs normal is an easy task and does not show screening ability.** A single gene often comes close. Samples come from resected tumors and neighbouring tissue, so nothing here shows detection of early disease in people not yet diagnosed, or in blood.
3. **Batch effects are not ruled out.** The public files lack the plate identifiers needed to check whether tumors and normals were processed separately. The cancer type check could also learn differences between per-cancer data files.
4. **Input must match TCGA.** Models expect log2(normalized RSEM + 1). Other pipelines need harmonizing first and may be refused or scored unreliably.
5. **Clinical baselines are basic.** They include age, stage, grade and, for prostate, Gleason score where recorded. They omit molecular subtype, such as breast receptor status or glioma IDH status, and treatment. Gains in BRCA and LGG in particular may mostly rediscover those known subtypes.
6. **Copy-number and mutation tables cover cohort frequency only.** Driver and target flags are screening hypotheses from one data source; they are not functional evidence. The public MC3 file covers only part of each cohort and has no LAML calls, so LAML uses the original WUSTL calls, which came from a different pipeline.
7. **Surface candidates are not safety-cleared.** Atlas normal tissue staining covers a limited set of vital tissues and depends on antibody quality.
8. **The Atlas (TCGA) prognostic columns are excluded from all model inputs.** They come from the same patients and would leak. They appear in gene tables as description only.
9. **No per-cancer longitudinal model.** The PSA simulator stays prostate-only because no comparable public tumor marker time series was added for the other cancers.
