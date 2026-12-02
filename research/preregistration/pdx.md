# Treatment-aware tumour-volume forecasts across six cancer types (PDX)

Written on 2026-11-17, before any model below has been fitted to this data or any forecast scored. Only counts (models, curves, treatments, measurement spacing) had been looked at. The analysis script records this file's SHA-256 with its results.

## Why this test

- **The gap:** the forecasting tests so far cover prostate PSA (84 patients) and one lung and bladder lesion per patient. The second of these found no model better than holding the last value flat, and neither test told the model which drug was given.
- **What this adds:** six cancer types, 62 treatments including untreated controls, dense measurements, and the drug as a model input.
- **The questions:**
  1. Does the recipe (a mechanistic curve, pulled toward the population, plus a learned correction, stacked with a baseline) beat simple baselines here?
  2. Does knowing the drug help?
  3. Does it carry over to a cancer type it never saw?

## Data

- **Source:** Gao et al., *Nature Medicine* 2015, 21:1318, Supplementary Table 2, sheet "PCT raw data". SHA-256 `c4b9a6903a4d1f76e3ddca4199039776d56bb99970aa5b7abe4f3abd732a0c6d`.
- **Content:** patient-derived xenografts in mice, one mouse per tumour model per treatment. The tumour volume in mm³ is recorded every 3 to 5 days.
- **Size:** 67,445 rows; 4,705 curves from 277 models.
- **Cancer types:** gastric (GC), colorectal (CRC), breast (BRCA), pancreatic (PDAC), non-small-cell lung (NSCLC), melanoma (CM).
- **Cleaning, fixed here:**
  - 38 rows with no tumour type are dropped.
  - Same-day measurements are averaged (58 rows).
  - Volumes of 0 are kept.
  - Nothing is imputed.
- **Labels:** each curve's labels are its cancer type plus each drug in its treatment, splitting combinations at " + ". "untreated" is a label of its own. Dose suffixes such as "-50mpk" are kept as part of the drug's name.

## Unit, split and folds

- **Unit:** one tumour model.
- **Split:** all of a model's curves are in the same split, so no test tumour is seen under another drug.
- **Test:** u < 0.40, where u is the first 8 hex digits of SHA-256(`"persephone-pdx-v1:" + model`) / 16^8.
- **Development:** every other model.
- **Folds:** five, by floor(5 × u) with the salt `"persephone-pdx-cv-v1:"`.
- **Early stopping:** development models with u < 0.20 under the salt `"persephone-pdx-es-v1:"`.

## Task and scoring

- **Scale and time:** y = log(1 + volume in mm³); time is days since the curve's first measurement.
- **Forecast:** from the first 3 measurements, every later measurement up to day 90.
- **Eligibility:** at least 2 such points.
- **Per curve:** RMSE in y.
- **Per model:** the mean over its curves.
- **Overall:** the mean over models.

## Models

These are as in `tumor_size.md` unless stated.

- **LV:** the last value, held flat.
- **SE:** a straight line through the 3 history points in y.
- **RG:** d0 × (exp(−k t) + exp(g t) − 1), with k and g between 1e-4 and 0.5 per day, and d0 up to 5,000 mm³.
- **ME:** RG with data residuals divided by 0.15 (caliper error in y) and a population pull on log k and log g. The population values come from the RG fits of the development curves used for training.
- **HR and HM:** the learned correction on RG and on ME.
  - **Grid:** 1-day steps to 90 days.
  - **Bound:** 0.05 per day in y.
  - **Inputs:** those of `tumor_size.md`, with the multi-hot labels above in place of the trial arm.
  - **Training:** as in `tumor_size.md`, but each curve is weighted by 1 / (its model's number of curves), so each tumour model counts equally.
- **ST:** w × (the better of HR and HM) + (1 − w) × (the baseline), with w on a grid of 0.05.

## Choosing, on development models only

- **Baseline:** whichever of LV and SE has the lower out-of-fold mean.
- **Candidate:** the lowest out-of-fold mean among ME, HR, HM and ST. One seed per fold.
- **Final training:** all development models, 5 seeds averaged in y, with early stopping on the early-stopping models.

## Main result

- **Measure:** per test model, the chosen model's mean RMSE minus the baseline's.
- **Estimate:** the mean over test models, with a 95% bootstrap interval (10,000 resamples of models, seed 42), and the two-sided Wilcoxon signed-rank test.
- **"Better"** only if the upper end is below 0. **"Worse"** if the lower end is above 0. Otherwise no difference is shown.

## Also reported, as descriptions

- **Every model on the test models:** median, IQR, mean, and wins and losses against the baseline.
- **By cancer type:** the main difference within each type.
- **Does the drug help:** seed 1 of HR, against HR trained the same way with no label inputs (seed 1), on the test models.
- **Transfer to an unseen cancer type:** for each type, HR with no label inputs is trained on the other five types' development models (seed 1) and scored on that type's test models, against the baseline.
- **The cross-validation table.**

## Run once

`scripts/run_pdx.py --final-test` writes `research/results/pdx/`, appends to its ledger, and refuses to run again.

## Limits known in advance

- **Mice, not patients:** the tumours are human, but they grow in mice; dosing and timing are not clinical.
- **One mouse per model per treatment,** so there are no replicates.
- **No genomics in the model,** though the source file has it for the same models.
- **Short curves:** the median curve ends near day 38.
- **Clinical meaning:** none on its own. This tests forecasting machinery under known treatment.
