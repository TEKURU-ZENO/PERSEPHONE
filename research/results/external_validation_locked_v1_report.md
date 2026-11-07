# PERSEPHONE Per-Cancer Specialists: External Validation Report

- **Generated (UTC):** `2026-11-02T09:13:38.958194+00:00`
- **Git commit:** `b4a8b52fa22e422270133b4fb41fcf13d2502c44` (working tree may contain uncommitted changes)
- **Command:** `python scripts/validate_external.py --seed 42`

> Research use only. These models are not diagnostic devices or treatment recommendations.

## 1. Design

Models were locked before any external sample was scored. No model, threshold or gene weight was refitted, and external labels were used only to score results.

**Cohorts:** CPTAC-3 (Li Y et al. Cancer Cell 2023;41:1397-1406.); CPTAC-2 (Mertins P et al. Nature 2016;534:55-62; Zhang B et al. Cell 2016;166:755-765; Vasaikar S et al. Cell 2019;177:1035-1049.); BEATAML1.0-COHORT (Tyner JW et al. Nature 2018;562:526-531.); CGCI-HTMCP-CC (Gagliardi A et al. Nat Commun 2020;11:1-12.); APOLLO-LUAD (Soltis AR et al. Cell Rep Med 2022;3:100819.).

**Pipeline bridge:** external data uses the GDC STAR pipeline, while the models use the older TCGA RSEM pipeline. A per-gene line was learned only from TCGA samples processed by both. It converts 18964 of 20530 genes, and on 2133 TCGA samples held out from the bridge, converted values correlate with the real ones at a median Spearman of 0.992 (5th percentile 0.982).

**Success criteria, fixed in code before the first run:**
- Tumor vs normal: AUROC at least 0.95, at least 90% of tumors called tumor and at least 90% of normals called normal, using the thresholds locked in training.
- Cancer type check: at most 10% of a cancer's own samples refused.
- Outcome: 95% CI of genomic minus clinical concordance excludes zero, with at least 20 events.

## 2. Summary

- Cancers with external data: **12**, from 3467 samples. The other 21 of 33 have no external test here.
- Tumor vs normal, tested with enough normals: **1 of 5** met all criteria (LUSC).
- Cancer type check: **8 of 12** met the criterion.
- Outcome, genomic models beating clinical variables externally: **1 of 8** (UCEC).
- Of the 2 tested cancers where training put a genomic model in use (CESC, HNSC), **0** replicated.

## 3. Tumor vs Normal Tissue

| Cancer | Tumors / normals | Training AUROC | External AUROC (95% CI) | Tumors called tumor | Normals called normal | Tumors called normal | Normals called tumor | Decided | Met criteria |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BRCA | 117 / 0 | 0.9988 | - | 100.0% | - | 0.0% | - | 100.0% | Not enough normals |
| COAD | 105 / 0 | 1.0000 | - | 100.0% | - | 0.0% | - | 100.0% | Not enough normals |
| HNSC | 205 / 68 | 0.9946 | 0.9887 (0.973-1.000) | 99.0% | 83.8% | 0.5% | 2.9% | 96.3% | No |
| KIRC | 342 / 153 | 0.9932 | 1.0000 (1.000-1.000) | 45.6% | 100.0% | 0.9% | 0.0% | 63.0% | No |
| LUAD | 368 / 232 | 0.9998 | 0.9987 (0.997-1.000) | 100.0% | 69.8% | 0.0% | 30.2% | 100.0% | No |
| LUSC | 133 / 106 | 0.9991 | 0.9941 (0.980-1.000) | 100.0% | 99.1% | 0.0% | 0.9% | 100.0% | Yes |
| UCEC | 459 / 45 | 0.9953 | 0.9668 (0.919-0.997) | 99.3% | 66.7% | 0.2% | 17.8% | 98.2% | No |

No trained model to test: CESC, GBM, LAML, OV, PAAD.

## 4. Outcome Risk

Models were trained mostly on progression-free interval and tested on overall survival, the endpoint these cohorts report, with shorter follow-up. External mutation data was not used, so mutation features add nothing here. Expect lower values than in TCGA.

| Cancer | Patients / events | Clinical inputs with data | Clinical C (95% CI) | Genomic C (95% CI) | Gain (95% CI) | Gain in TCGA | Genomic features | In use after training | Replicated |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| CESC | 72 / 72 | age, stage, grade | 0.599 (0.503-0.684) | 0.493 (0.405-0.581) | -0.106 (-0.193, -0.024) | +0.124 | atlas_panel | Yes | No |
| GBM | 190 / 143 | age | 0.612 (0.558-0.663) | 0.611 (0.555-0.660) | -0.001 (-0.050, +0.050) | -0.011 | atlas_panel | No | No |
| HNSC | 106 / 39 | age, stage, grade | 0.565 (0.452-0.673) | 0.588 (0.474-0.697) | +0.023 (-0.055, +0.089) | +0.077 | atlas_panel | Yes | No |
| KIRC | 199 / 32 | age, stage, grade | 0.754 (0.648-0.853) | 0.763 (0.663-0.861) | +0.008 (-0.012, +0.026) | +0.006 | atlas_panel | No | No |
| LUAD | 291 / 140 | age, stage | 0.618 (0.569-0.670) | 0.630 (0.581-0.690) | +0.012 (-0.014, +0.040) | +0.019 | transcriptome_mutations | No | No |
| LUSC | 103 / 32 | age, stage | 0.614 (0.518-0.711) | 0.590 (0.492-0.689) | -0.024 (-0.080, +0.025) | +0.021 | atlas_panel | No | No |
| PAAD | 158 / 128 | age, stage, grade | 0.620 (0.570-0.668) | 0.621 (0.564-0.676) | +0.001 (-0.046, +0.052) | +0.014 | transcriptome | No | No |
| UCEC | 223 / 33 | age, stage, grade | 0.630 (0.517-0.731) | 0.659 (0.545-0.754) | +0.030 (+0.006, +0.053) | +0.039 | transcriptome | No | Yes |

Too few events or no survival data: BRCA (0 events), COAD (0 events), LAML (0 events), OV (0 events).

## 5. Cancer Type Check and Familiarity Check

Both checks can refuse a sample in the app. The results above score every sample regardless, so a refusal rate here means that share of real use would get no answer.

| Cancer | Cohorts | Samples | Correct top choice | Own samples refused by type check | Refused by familiarity check | Most often confused with |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BRCA | CPTAC-2 | 117 | 97.4% | 1.7% | 0.0% | LUAD (1), UCEC (1), HNSC (1) |
| CESC | CGCI-HTMCP-CC | 161 | 67.1% | 3.7% | 25.5% | HNSC (35), UCEC (4), LUSC (3) |
| COAD | CPTAC-2 | 105 | 60.0% | 1.9% | 1.0% | READ (37), LUAD (5) |
| GBM | CPTAC-3 | 252 | 5.2% | 13.1% | 69.4% | LGG (128), KIRC (101), HNSC (9) |
| HNSC | CPTAC-3 | 273 | 65.9% | 14.3% | 22.0% | KIRC (53), LUAD (26), BRCA (11) |
| KIRC | CPTAC-3 | 495 | 99.4% | 0.0% | 0.0% | LUAD (2), KICH (1) |
| LAML | BEATAML1.0-COHORT | 340 | 97.9% | 0.9% | 2.4% | LUAD (5), HNSC (1), PAAD (1) |
| LUAD | APOLLO-LUAD, CPTAC-3 | 600 | 92.3% | 0.2% | 37.0% | KIRC (27), LUSC (13), MESO (2) |
| LUSC | CPTAC-3 | 239 | 26.4% | 7.5% | 1.3% | LUAD (127), HNSC (26), KIRC (22) |
| OV | CPTAC-2 | 101 | 16.8% | 19.8% | 3.0% | LUAD (48), UCEC (24), READ (4) |
| PAAD | CPTAC-3 | 280 | 91.8% | 0.4% | 1.8% | KIRC (21), LUAD (2) |
| UCEC | CPTAC-3 | 504 | 45.6% | 12.7% | 68.5% | KIRC (142), CESC (73), LUAD (49) |

## 6. Limitations

1. **Coverage is partial.** Most cancer types have no external test here, so their results remain TCGA-only.
2. **Different endpoints.** Training mostly used progression-free interval and testing uses overall survival, with a median follow-up of about two years in CPTAC-3. A failure to replicate may partly reflect this.
3. **Different populations.** CGCI-HTMCP-CC comes from a Ugandan cohort with high HIV prevalence, and treatment differs from TCGA. BEAT-AML has no usable survival times in its public clinical file.
4. **Diagnosis mapping is approximate.** Cancer types come from recorded site and diagnosis. Kidney renal cell carcinoma, NOS in CPTAC-3 is treated as clear cell.
5. **The bridge is an approximation.** It removes average differences between pipelines, not sample-level or laboratory effects. It may understate what a study-specific correction could achieve, but it works on a single sample, as the app must.
6. **CPTAC normals are tissue next to tumors.** This still does not show screening ability.
