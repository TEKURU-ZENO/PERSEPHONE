# Outcome Models v2: Survival Test

- **Run (UTC):** `2026-11-05T17:38:49.420803+00:00`
- **Runs of this test so far:** 1
- **Model:** `log_200genes_penalty1000`
- **Design, fixed before testing:** `research/preregistration/outcome_v2.md`

> Research use only, not a prognosis for an individual. These cohorts have no consistent stage field, so this tests gain over age, not over stage. No clinician reviewed these results.

## Result

Mean gain in concordance over age alone, across 3 cohorts: **-0.003** (95% CI -0.073 to +0.067). This does not meet the fixed rule for adding value.

Current genomic models, scored the same way: +0.011 (95% CI -0.054 to +0.077).

| Cancer | Cohort | Donors / deaths | Age alone C | Signature C | Gain (95% CI) | Replicated | Current genomic gain (95% CI) | Current replicated |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| PAAD | PACA-AU | 80 / 53 | 0.600 | 0.634 | +0.034 (-0.061, +0.122) | No | +0.013 (-0.110, +0.122) | No |
| OV | OV-AU | 72 / 64 | 0.552 | 0.451 | -0.101 (-0.210, +0.007) | No | -0.023 (-0.106, +0.042) | No |
| KIRC | RECA-EU | 64 / 23 | 0.491 | 0.547 | +0.057 (-0.081, +0.201) | No | +0.044 (-0.095, +0.192) | No |

Too few deaths or no model: LIRI-JP (18 deaths).

## Relapse from Cycle 1: exploratory

These 84 patients (19 relapses) were seen before this analysis and there is no untouched cohort, so this is not a validation. Leave-one-out estimates run low with so few relapses, so compare rows rather than reading them as the true AUROC.

| Features | Leave-one-out AUROC | Difference from nadir (95% CI) | Bruchovsky to Shaw | Shaw to Bruchovsky |
| :--- | :--- | :--- | :--- | :--- |
| log_nadir | 0.590 | Baseline | 0.814 | 0.679 |
| log_nadir, time_to_nadir | 0.577 | -0.013 (-0.047, +0.006) | 0.671 | 0.667 |
| log_nadir, decline_rate | 0.614 | +0.023 (-0.020, +0.072) | 0.757 | 0.605 |
| log_nadir, log_baseline | 0.599 | +0.009 (-0.080, +0.085) | 0.771 | 0.684 |

No candidate beat nadir alone, so nadir stays the reference. The intensity floor did not beat nadir either, so the app no longer shows the intensity index or its band.

## What this does not show

This tests a small number of cohorts against age alone, in a different RNA-seq pipeline. A gain here could reflect stage rather than biology. It does not show a model helps any individual patient.
