# PERSEPHONE Tumor Intelligence Layer: Validation Report

- **Generated (UTC):** `2026-11-02T07:40:48.560820+00:00`
- **Git commit:** `b4a8b52fa22e422270133b4fb41fcf13d2502c44` (working tree may contain uncommitted changes)
- **Command:** `python scripts/train_tumor_intelligence.py --restarts 10 --seed 42`
- **Random seed:** `42`

> Research use only. Neither model is a diagnostic device or a treatment recommendation.

## 1. Patient Intensity Simulator

A hierarchical log-kinetic model of PSA with a cumulative resistance drift. Scope: prostate cancer on intermittent androgen suppression. PSA is a biomarker of activity, not tumor size.

All results use 5-fold patient-level cross-validation: a test patient contributes nothing to the population model, and only that patient's Cycle 1 is used to personalize the Cycle 2 forecast.

### Cycle 1 to Cycle 2 forecast (log-PSA RMSE, paired on the same patients)

| Comparator | N | This model (median) | Comparator (median) | This model better | Wilcoxon p (two-sided) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Lotka-Volterra | 85 | 1.056 | 1.517 | 61/85 | 8.72e-07 |
| Single Exponential | 85 | 1.056 | 1.647 | 68/85 | 5.60e-08 |
| LVCF | 85 | 1.056 | 2.213 | 73/85 | 1.03e-11 |
| Linear Extrapolation | 85 | 1.056 | 2.843 | 79/85 | 2.86e-14 |

Across all 86 patients this model could score (the table uses only those also scored by the comparator), median log-PSA RMSE is 1.052 [IQR 0.657, 1.546], so a typical forecast is off by a factor of about 2.9.

### Prediction interval coverage (held-out patients)

- Nominal 80%: observed 84.1%
- Nominal 95%: observed 97.3%

### Tracking: refit as visits arrive (log-PSA error across all forecasts)

| Horizon | Forecasts | Model RMSE | Last-observation RMSE | Model median error | Last-observation median error |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Next visit | 1281 | 0.677 | 0.833 | 0.218 | 0.276 |
| About 6 months | 1075 | 0.974 | 1.917 | 0.474 | 1.184 |

### Does the intensity score relate to relapse? (dataset's own labels, Cycle 1 data only)

- Patients: 84 (19 relapsed)
- Intensity floor AUROC: 0.551 (95% CI 0.39-0.70)
- Cycle 1 nadir PSA AUROC: 0.670 (95% CI 0.54-0.79)

## 2. Malignancy Classifier

Dataset: Breast Cancer Wisconsin (Diagnostic): 569 fine-needle-aspirate breast masses, 30 nuclear features. Street WN, Wolberg WH, Mangasarian OL. Proc SPIE 1993;1905:861-870. UCI ML Repository.

Scope: breast masses described by these fine-needle-aspirate features only. It does not detect other cancers and cannot assess a patient without these measurements.

Selected by cross-validation on the development set: `logistic_regression` (no recalibration). Locked test set: 114 masses (42 malignant), unused for selection, calibration or thresholds.

| Metric | Result |
| :--- | :--- |
| AUROC | 0.9960 (95% CI 0.986-1.000) |
| Baseline logistic regression AUROC | 0.9960 |
| Brier score | 0.0213 (baseline 0.0213) |
| Expected calibration error | 0.0302 |
| Decided (not INDETERMINATE) | 93.0% (8 indeterminate) |
| Missed malignancies among decided | 1 |
| False malignant calls among decided | 0 |

## 3. Limitations

1. **No external validation.** Both models are evaluated within one dataset each. Independent cohorts are required before any accuracy claim generalizes.
2. **Different populations.** The simulator covers prostate cancer and the classifier covers breast masses, so no single patient is served by both today.
3. **Scenarios are not causal.** The simulator learned from observed intermittent schedules. Projections under other schedules are not evidence that one schedule is better.
4. **The Wisconsin dataset is small and easy.** High scores on it are well known and do not show readiness for clinical use.
5. **Model design used this cohort.** The kinetic structure was chosen while looking at these patients' results, which can make held-out results somewhat optimistic.
6. **The intensity index is descriptive.** Compare its relapse AUROC with Cycle 1 nadir above before treating it as a risk score.
7. **Classifier revised after a first look.** The recalibration rule was added after seeing that the first version's locked-test Brier score was worse than baseline, so this test set is no longer fully untouched.
