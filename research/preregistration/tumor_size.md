# Tumour-size forecasts in a second cohort: lung and bladder cancer

Written on 2026-11-16, before any model below has been fitted to this cohort or any forecast scored. Only counts of patients and measurements had been looked at. The analysis script records this file's SHA-256 with its results.

## Why this test

- **The gap:** every temporal result so far is PSA in prostate cancer, in one group of 84 patients.
- **What this adds:** different people, different cancers (non-small-cell lung, bladder), different treatment (atezolizumab or docetaxel), and a different measurement (a lesion's diameter on CT).
- **The question:** does the same recipe (a mechanistic curve, pulled toward the population, plus a learned correction, stacked with a simple baseline) forecast better than the simple baselines here too?

## Data

- **Source:** S1 Data of Ghaffari Laleh et al., *PLOS Computational Biology* 2022, e1009822 (CC BY 4.0). SHA-256 `ffca72e8b9a54129d2245c315ba89d8169e63dbd2c971119a63f454e5fe63e3d`.
- **Content:** 1,472 patients from five trials, 8,560 rows. Each row is a day relative to treatment start and the longest diameter in mm of one target lesion.
- **Labels:** the file names trials and arms only as `Study_N_Arm_M`. The paper lists four lung trials and one bladder trial; the file does not say which number is which, and this analysis does not assume it.
- **Cleaning, fixed here:**
  - Visits marked not evaluable are dropped and counted (123 rows).
  - Two measurements on the same day are averaged (7 rows).
  - Nothing is imputed.
- **Eligible patients:** at least 5 measurements (819 patients). The first 3 are the history; the rest are forecast.

## Split

- **Test:** u < 0.40, where u is the first 8 hex digits of SHA-256(`"persephone-tumor-size-v1:" + study + ":" + patient id`) / 16^8.
- **Development:** everyone else.
- **Folds:** five, by floor(5 × u) with the salt `"persephone-tumor-size-cv-v1:"`.
- **Early stopping:** development patients with u < 0.20 under the salt `"persephone-tumor-size-es-v1:"`.

## Task and scoring

- **Scale:** y = log(1 + diameter in mm). Diameters of 0 (lesion gone) are kept.
- **Time:** days since the patient's first measurement.
- **Forecast:** from the first 3 measurements, every later measurement.
- **Score:** RMSE in y over a patient's forecast points. Mean absolute error in mm is also reported.

## Models

- **LV, last value:** the third measurement, held flat.
- **SE, single exponential:** a least-squares line through the 3 history points in y, extended.
- **RG, regression and growth:** d(t) = d0 × (exp(−k t) + exp(g t) − 1), floored at 0. This is the two-part curve of Stein and colleagues: a fraction shrinking at rate k and a fraction growing at rate g, the same sensitive-and-resistant idea as the Lotka–Volterra model without competition. d0, k and g are fitted by least squares in y, with k and g between 1e-5 and 0.05 per day.
- **ME, mixed-effects RG:** the same fit, with data residuals divided by 0.1 (taken as measurement error in y) and added residuals (log θ − μ)/σ for k and g. μ and σ are the mean and standard deviation of log k and log g from the RG fits of the development patients used for training.
- **HR, hybrid on RG, and HM, hybrid on ME:**
  - **Start:** the third measurement.
  - **Rate:** dy/dt = (the base curve's rate of change in y) + 0.01 × N(z) per day.
  - **Network N:** inputs → 32 → 32 → 1, tanh throughout, so the correction is bounded at 0.01 per day.
  - **Inputs z:** current y; time since the third measurement; the change in y over the history; the SE slope; the base curve's log k and log g; the day of the third measurement; and which of the 14 arms.
  - **Integration:** 7-day steps to 770 days. With the network off, the forecast is exactly the base curve shifted to start at the third measurement.
  - **Training:** Adam, learning rate 3e-3, weight decay 1e-4, at most 300 epochs, patience 30, loss = mean over patients of each patient's mean squared error in y.
- **ST, stack:** w × (forecast of the better of HR and HM) + (1 − w) × (forecast of the baseline), in y. w is 0, 0.05, …, 1, chosen on out-of-fold forecasts.

## Choosing, on development patients only

- **Baseline to beat:** whichever of LV and SE has the lower out-of-fold mean RMSE.
- **Candidate:** among ME, HR, HM and ST, the lowest out-of-fold mean RMSE. One seed per fold.
- **Final training:** all development patients, 5 seeds (1 to 5) averaged in y, early stopping on the early-stopping patients.

## Main result

- **Measure:** per test patient, RMSE of the chosen model minus RMSE of the baseline.
- **Estimate:** the mean, with a 95% bootstrap interval (10,000 resamples of patients, seed 42), and the two-sided Wilcoxon signed-rank test.

## What may be claimed

- **"Better than the baseline"** only if the interval's upper end is below 0.
- **"Worse"** if its lower end is above 0.
- **Otherwise:** no difference is shown.

## Also reported, as descriptions

- **Every model on test patients:** median, IQR, mean, and wins and losses against the baseline.
- **By study:** the main difference within each of the five studies.
- **Transfer to an unseen study:** for each study in turn, HR without the arm input is trained on the other four studies' development patients (seed 1) and scored on that study's test patients, against the baseline. This asks whether the correction carries to a trial, and in one case a cancer type, it never saw.
- **The cross-validation table.**

## Run once

`scripts/run_tumor_size.py --final-test` writes `research/results/tumor_size/`, appends to its ledger, and refuses to run again.

## Limits known in advance

- **One lesion per patient,** not the whole tumour burden.
- **No patient covariates:** no genomics, histology, line of therapy or dose.
- **Selected patients:** those with 5 or more measurements stayed on study longer than most.
- **Unlabelled arms:** which arm is which drug is not in the file.
- **Clinical meaning:** a better forecast of a diameter says nothing about treatment benefit.
