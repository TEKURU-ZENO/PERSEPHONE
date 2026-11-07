# Cancer Typing v2: Untouched Test

- **Run (UTC):** `2026-11-05T16:10:39.975458+00:00`
- **Runs of this test so far:** 1
- **Model:** `log_tcga_100pc`, trained on {'TCGA': 11094, 'CPTAC-3': 2556, 'CPTAC-2': 323, 'BEATAML1.0-COHORT': 340, 'CGCI-HTMCP-CC': 161, 'APOLLO-LUAD': 87}
- **Design, fixed before testing:** `research/preregistration/cancer_typing_v2.md`

> Research use only. These cohorts have known diagnoses, so this is not a test on cancers of unknown primary. No clinician reviewed these results.

## Result

Primary tumors: 1104 samples across 11 cancers. The new model counts as better only if the interval excludes zero.

| Measure | New model | Current router |
| :--- | :--- | :--- |
| Mean per-cancer recall | 67.2% | 49.7% |
| Pooled accuracy | 83.7% | 75.5% |

Difference in mean per-cancer recall: **+17.5 points** (95% CI +11.1 to +23.5). The new model is better by the fixed rule.

Without DLBC, which is 567 of these samples, pooled accuracy is 73.4% for the new model and 62.6% for the current router.

## By pipeline and sample type

PCAWG is FPKM-UQ, which the current router's conversion was not built for, so its PCAWG figures are not a fair baseline.

| Group | Samples | Cancers | New, per-cancer | Current, per-cancer | New, pooled | Current, pooled |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| GDC STAR, primary | 818 | 7 | 81.3% | 55.4% | 92.8% | 87.3% |
| PCAWG, primary | 286 | 5 | 47.9% | 35.1% | 57.7% | 41.6% |
| Metastatic or recurrent | 164 | 6 | 38.8% | 35.2% | 55.5% | 50.6% |

## Each cancer, primary tumors

| Cancer | Samples | Cohorts | New | Current | New model most often said |
| :--- | :--- | :--- | :--- | :--- | :--- |
| BRCA | 145 | CMI-MBC, EXCEPTIONAL_RESPONDERS-ER | 95.9% | 96.6% | ESCA (3), LUAD (1), READ (1) |
| COAD | 9 | EXCEPTIONAL_RESPONDERS-ER | 22.2% | 11.1% | READ (4), LUAD (1), PAAD (1) |
| DLBC | 567 | CGCI-HTMCP-DLBCL, CTSP-DLBCL1, NCICCR-DLBCL | 93.5% | 87.7% | ESCA (12), SARC (5), BLCA (5) |
| ESCA | 11 | EXCEPTIONAL_RESPONDERS-ER, PCAWG ESAD-UK | 45.5% | 9.1% | PAAD (2), CESC (2), READ (1) |
| GBM | 4 | EXCEPTIONAL_RESPONDERS-ER | 75.0% | 0.0% | LUAD (1) |
| KIRC | 64 | PCAWG RECA-EU | 50.0% | 81.2% | CESC (26), KIRP (6) |
| LIHC | 68 | PCAWG LIRI-JP | 75.0% | 72.1% | CHOL (11), CESC (5), LUAD (1) |
| LUAD | 51 | CDDP_EAGLE-1, EXCEPTIONAL_RESPONDERS-ER | 90.2% | 88.2% | ESCA (4), LUSC (1) |
| OV | 66 | PCAWG OV-AU | 1.5% | 0.0% | CESC (54), UCEC (11) |
| PAAD | 81 | PCAWG PACA-AU | 98.8% | 22.2% | SARC (1) |
| PRAD | 38 | CMI-MPC | 92.1% | 78.9% | ESCA (3) |

## The uncertain output

The threshold of 0.00 was fixed before testing, aiming for 90.0% accuracy on answered tumors in the training cohorts, where it answered 100.0%.

On the untouched primary tumors, the model answered **100.0%**, with **83.7%** accuracy on those. It never said it was uncertain, because the training cohorts already reached the target with every tumor answered, so this output did nothing in this test.

## What this does not show

Only 11 of 33 cancers have an untouched test here. These cohorts are not cancers of unknown primary, and they differ from the published CUP-AI-Dx test, so that comparison is context only.
