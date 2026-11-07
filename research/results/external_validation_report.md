# PERSEPHONE Per-Cancer Specialists: External Validation Report

- **Generated (UTC):** `2026-11-02T09:28:48.197761+00:00`
- **Git commit:** `b4a8b52fa22e422270133b4fb41fcf13d2502c44` (working tree may contain uncommitted changes)
- **Command:** `python scripts/validate_external.py --seed 42`

> Research use only. These models are not diagnostic devices or treatment recommendations.

## 0. Read This First: This Is a Second Analysis

The untouched test is in `external_validation_locked_v1_report.md`. A review of that run found near-silent genes, mostly small RNAs, that measure differently between pipelines and appeared to drive some misclassification. Those genes were then removed, using only agreement on TCGA samples held out from the bridges, and all models were retrained. The success criteria did not change, but the change was prompted by these same external cohorts, so any improvement below is not independent evidence. It needs a new cohort to confirm.

| Criterion met | First run (untouched) | This run (after the change) |
| :--- | :--- | :--- |
| Tumor vs normal | 1 of 5 | 2 of 5 |
| Cancer type check | 8 of 12 | 8 of 12 |
| Outcome replicated | 1 of 8 | 1 of 8 |
| Outcome replicated, genomic models in use | 0 of 2 | 0 of 3 |

| Cancer | Correct top choice, first | Correct top choice, this run | Familiarity refused, first | Familiarity refused, this run | Normals called normal, first | Normals called normal, this run |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BRCA | 97.4% | 98.3% | 0.0% | 0.9% | - | - |
| CESC | 67.1% | 62.1% | 25.5% | 8.1% | - | - |
| COAD | 60.0% | 73.3% | 1.0% | 1.0% | - | - |
| GBM | 5.2% | 4.0% | 69.4% | 36.1% | - | - |
| HNSC | 65.9% | 68.9% | 22.0% | 10.3% | 83.8% | 91.2% |
| KIRC | 99.4% | 99.0% | 0.0% | 0.0% | 100.0% | 100.0% |
| LAML | 97.9% | 98.8% | 2.4% | 4.7% | - | - |
| LUAD | 92.3% | 84.5% | 37.0% | 1.2% | 69.8% | 72.0% |
| LUSC | 26.4% | 59.4% | 1.3% | 0.0% | 99.1% | 99.1% |
| OV | 16.8% | 32.7% | 3.0% | 2.0% | - | - |
| PAAD | 91.8% | 95.4% | 1.8% | 0.7% | - | - |
| UCEC | 45.6% | 65.9% | 68.5% | 23.6% | 66.7% | 66.7% |

## 1. Design

In this run, models were fixed before scoring and external labels were used only to score results. See section 0 for why this is not an independent test.

**Cohorts:** CPTAC-3 (Li Y et al. Cancer Cell 2023;41:1397-1406.); CPTAC-2 (Mertins P et al. Nature 2016;534:55-62; Zhang B et al. Cell 2016;166:755-765; Vasaikar S et al. Cell 2019;177:1035-1049.); BEATAML1.0-COHORT (Tyner JW et al. Nature 2018;562:526-531.); CGCI-HTMCP-CC (Gagliardi A et al. Nat Commun 2020;11:1-12.); APOLLO-LUAD (Soltis AR et al. Cell Rep Med 2022;3:100819.).

**Pipeline bridge:** external data uses the GDC STAR pipeline, while the models use the older TCGA RSEM pipeline. A per-gene line was learned only from TCGA samples processed by both. It converts 18964 of 20530 genes, and on 2133 TCGA samples held out from the bridge, converted values correlate with the real ones at a median Spearman of 0.992 (5th percentile 0.982).

**Success criteria, fixed in code before the first run:**
- Tumor vs normal: AUROC at least 0.95, at least 90% of tumors called tumor and at least 90% of normals called normal, using the thresholds locked in training.
- Cancer type check: at most 10% of a cancer's own samples refused.
- Outcome: 95% CI of genomic minus clinical concordance excludes zero, with at least 20 events.

## 2. Summary

- Cancers with external data: **12**, from 3467 samples. The other 21 of 33 have no external test here.
- Tumor vs normal, tested with enough normals: **2 of 5** met all criteria (HNSC, LUSC).
- Cancer type check: **8 of 12** met the criterion.
- Outcome, genomic models beating clinical variables externally: **1 of 8** (UCEC).
- Of the 3 tested cancers where training put a genomic model in use (CESC, HNSC, KIRC), **0** replicated.

## 3. Tumor vs Normal Tissue

| Cancer | Tumors / normals | Training AUROC | External AUROC (95% CI) | Tumors called tumor | Normals called normal | Tumors called normal | Normals called tumor | Decided | Met criteria |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BRCA | 117 / 0 | 0.9989 | - | 100.0% | - | 0.0% | - | 100.0% | Not enough normals |
| COAD | 105 / 0 | 1.0000 | - | 100.0% | - | 0.0% | - | 100.0% | Not enough normals |
| HNSC | 205 / 68 | 0.9938 | 0.9890 (0.974-1.000) | 94.6% | 91.2% | 0.5% | 2.9% | 94.9% | Yes |
| KIRC | 342 / 153 | 0.9928 | 1.0000 (1.000-1.000) | 52.6% | 100.0% | 0.9% | 0.0% | 67.9% | No |
| LUAD | 368 / 232 | 0.9998 | 0.9978 (0.995-1.000) | 99.7% | 72.0% | 0.3% | 28.0% | 100.0% | No |
| LUSC | 133 / 106 | 0.9990 | 0.9941 (0.980-1.000) | 100.0% | 99.1% | 0.0% | 0.9% | 100.0% | Yes |
| UCEC | 459 / 45 | 0.9962 | 0.9640 (0.915-0.997) | 99.1% | 66.7% | 0.2% | 17.8% | 98.0% | No |

No trained model to test: CESC, GBM, LAML, OV, PAAD.

## 4. Outcome Risk

Models were trained mostly on progression-free interval and tested on overall survival, the endpoint these cohorts report, with shorter follow-up. External mutation data was not used, so mutation features add nothing here. Expect lower values than in TCGA.

| Cancer | Patients / events | Clinical inputs with data | Clinical C (95% CI) | Genomic C (95% CI) | Gain (95% CI) | Gain in TCGA | Genomic features | In use after training | Replicated |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| CESC | 72 / 72 | age, stage, grade | 0.599 (0.503-0.684) | 0.517 (0.426-0.606) | -0.082 (-0.177, +0.008) | +0.119 | transcriptome | Yes | No |
| GBM | 190 / 143 | age | 0.612 (0.558-0.663) | 0.597 (0.545-0.647) | -0.015 (-0.079, +0.046) | -0.013 | transcriptome | No | No |
| HNSC | 106 / 39 | age, stage, grade | 0.565 (0.452-0.673) | 0.589 (0.471-0.701) | +0.024 (-0.062, +0.099) | +0.076 | atlas_panel | Yes | No |
| KIRC | 199 / 32 | age, stage, grade | 0.754 (0.648-0.853) | 0.762 (0.661-0.862) | +0.007 (-0.013, +0.025) | +0.014 | atlas_panel | Yes | No |
| LUAD | 291 / 140 | age, stage | 0.618 (0.569-0.670) | 0.635 (0.586-0.692) | +0.018 (-0.010, +0.048) | +0.014 | transcriptome_mutations | No | No |
| LUSC | 103 / 32 | age, stage | 0.614 (0.518-0.711) | 0.613 (0.519-0.703) | -0.002 (-0.043, +0.038) | +0.028 | transcriptome_mutations | No | No |
| PAAD | 158 / 128 | age, stage, grade | 0.620 (0.570-0.668) | 0.622 (0.564-0.680) | +0.002 (-0.047, +0.055) | +0.016 | transcriptome | No | No |
| UCEC | 223 / 33 | age, stage, grade | 0.630 (0.517-0.731) | 0.658 (0.543-0.755) | +0.028 (+0.001, +0.054) | +0.014 | transcriptome | No | Yes |

Too few events or no survival data: BRCA (0 events), COAD (0 events), LAML (0 events), OV (0 events).

## 5. Cancer Type Check and Familiarity Check

Both checks can refuse a sample in the app. The results above score every sample regardless, so a refusal rate here means that share of real use would get no answer.

| Cancer | Cohorts | Samples | Correct top choice | Own samples refused by type check | Refused by familiarity check | Most often confused with |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BRCA | CPTAC-2 | 117 | 98.3% | 0.9% | 0.9% | UCEC (1), HNSC (1) |
| CESC | CGCI-HTMCP-CC | 161 | 62.1% | 5.6% | 8.1% | ESCA (36), HNSC (14), UCEC (4) |
| COAD | CPTAC-2 | 105 | 73.3% | 1.0% | 1.0% | READ (26), LUAD (1), BRCA (1) |
| GBM | CPTAC-3 | 252 | 4.0% | 18.7% | 36.1% | LGG (222), KIRC (9), ESCA (7) |
| HNSC | CPTAC-3 | 273 | 68.9% | 20.5% | 10.3% | ESCA (49), LUAD (13), BRCA (13) |
| KIRC | CPTAC-3 | 495 | 99.0% | 0.4% | 0.0% | KIRP (2), BRCA (2), KICH (1) |
| LAML | BEATAML1.0-COHORT | 340 | 98.8% | 0.9% | 4.7% | LUAD (3), BRCA (1) |
| LUAD | APOLLO-LUAD, CPTAC-3 | 600 | 84.5% | 0.2% | 1.2% | LUSC (87), ESCA (3), PAAD (1) |
| LUSC | CPTAC-3 | 239 | 59.4% | 2.5% | 0.0% | LUAD (85), HNSC (7), ESCA (2) |
| OV | CPTAC-2 | 101 | 32.7% | 18.8% | 2.0% | UCEC (27), LUAD (21), BRCA (13) |
| PAAD | CPTAC-3 | 280 | 95.4% | 0.0% | 0.7% | BRCA (4), LUAD (4), COAD (3) |
| UCEC | CPTAC-3 | 504 | 65.9% | 10.7% | 23.6% | CESC (79), KIRC (37), LUAD (36) |

## 6. Limitations

1. **Coverage is partial.** Most cancer types have no external test here, so their results remain TCGA-only.
2. **Different endpoints.** Training mostly used progression-free interval and testing uses overall survival, with a median follow-up of about two years in CPTAC-3. A failure to replicate may partly reflect this.
3. **Different populations.** CGCI-HTMCP-CC comes from a Ugandan cohort with high HIV prevalence, and treatment differs from TCGA. BEAT-AML has no usable survival times in its public clinical file.
4. **Diagnosis mapping is approximate.** Cancer types come from recorded site and diagnosis. Kidney renal cell carcinoma, NOS in CPTAC-3 is treated as clear cell.
5. **The bridge is an approximation.** It removes average differences between pipelines, not sample-level or laboratory effects. It may understate what a study-specific correction could achieve, but it works on a single sample, as the app must.
6. **CPTAC normals are tissue next to tumors.** This still does not show screening ability.
