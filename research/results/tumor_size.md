# Tumour-size forecasts in lung and bladder cancer: result

Run once on 2026-11-17, under `research/preregistration/tumor_size.md`. The design's and the data file's hashes are recorded in `tumor_size/results.json`, and the run is in `tumor_size/test_run_ledger.jsonl`.

## Main result

Forecasts of a target lesion's longest diameter, from its first three measurements, for 292 held-out patients from five atezolizumab and docetaxel trials (Ghaffari Laleh et al. 2022).

| | Value |
|---|---|
| **RMSE in log(1 + mm), stack minus last value, mean per patient** | **−0.0007 (95% interval −0.0024 to +0.0009)** |
| Wilcoxon signed-rank, two-sided | p = 0.95 |
| Stack better, worse | 143 patients, 149 patients |

**By the rule written in advance, no difference is shown.**

**What was chosen:** cross-validation on 527 development patients put 0.05 of the weight on the hybrid and 0.95 on the last value. The chosen model is in effect the last value.

## Every model, test patients

| Model | Median RMSE (IQR) | Mean | Mean absolute error, mm | Wins, losses against last value |
|---|---|---|---|---|
| **Last value (baseline)** | 0.139 (0.066 to 0.266) | 0.253 | 5.1 | |
| Single exponential | 0.272 (0.090 to 0.614) | 0.434 | 9.4 | 81, 197 |
| Regression and growth (RG) | 0.332 (0.145 to 0.706) | 0.494 | 16.7 | 74, 218 |
| Mixed-effects RG | 0.252 (0.119 to 0.548) | 0.402 | 12.0 | 84, 208 |
| Hybrid on RG | 0.237 (0.130 to 0.485) | 0.386 | 8.5 | 71, 221 |
| Hybrid on mixed-effects RG | 0.224 (0.104 to 0.450) | 0.344 | 7.2 | 98, 194 |
| Stack | 0.138 (0.065 to 0.257) | 0.252 | 5.1 | 143, 149 |

The cross-validation table (out-of-fold mean RMSE, development patients):

| Model | Last value | Single exp. | RG | ME | HR | HM | Stack |
|---|---|---|---|---|---|---|---|
| RMSE | 0.285 | 0.456 | 0.549 | 0.429 | 0.412 | 0.376 | 0.284 |

## What this shows

- **Holding the last measurement flat is the best forecast here.** With scans about six weeks apart and many lesions changing little, every curve that extrapolates growth or shrinkage did worse.
- **The same ranking as in prostate cancer, one level down.** As in the PSA tests:
  - Pulling patients toward the population helped the mechanistic curve (mean 0.494 to 0.402).
  - The learned correction helped further (0.386 and 0.344).
  - In PSA the hybrid ended up ahead of the simple baselines; here it did not.
- **No study broke the pattern.** The stack-minus-last-value interval included 0 in all five studies.
- **The correction did not transfer to an unseen trial:** trained without a study, the hybrid was worse than the last value on that study in all five cases.

| Held-out study | Difference, hybrid trained without it minus last value | Wins, losses |
|---|---|---|
| Study 1 | +0.042 (−0.111 to +0.173) | 6, 15 |
| Study 2 | +0.111 (−0.018 to +0.221) | 8, 22 |
| Study 3 | +0.044 (−0.006 to +0.091) | 31, 54 |
| Study 4 | +0.168 (+0.122 to +0.218) | 27, 99 |
| Study 5 | +0.186 (+0.014 to +0.355) | 8, 20 |

## What this does and does not change

- **Earlier claims still stand.** This test does not overturn the prostate results (`hybrid_ode.md`, `next_cycle.md`). Those are about PSA under intermittent androgen suppression, and they stand as written.
- **What it does show:** those results do not generalise as a recipe. On a second cohort, with a different cancer, treatment and measurement, the hybrid approach does not beat the simplest baseline.
- **What it would take:** the gain would need inputs this file lacks, such as the whole tumour burden, new lesions, treatment line, biomarkers or ctDNA. A model that beats the last value would most likely need to know which tumours are about to change.

## Limits

- One target lesion per patient, not the whole tumour burden.
- No covariates.
- Arms are unlabelled in the file.
- Patients with 5 or more measurements stayed on study longer than most.
