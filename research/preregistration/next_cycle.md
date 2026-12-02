# Next-cycle PSA forecasts: beating the single exponential

Written on 2026-11-12, before any of the models below has been built or any cycle-3 or cycle-4 forecast has been scored. The analysis script records this file's SHA-256 with its results.

## Why a new test

- **What happened in the cycle-2 test:** the hybrid neural ODE beat Lotka–Volterra on held-out patients (`research/results/hybrid_ode.md`), but it did not beat a single-exponential curve fitted to the previous cycle.
- **Why it cannot be reused:** the 41 test patients' cycle-2 results have now been seen. Improving a model and judging it on them again would be tuning on the test.
- **What this test uses instead:** an endpoint no model in this project has scored, the next cycle after cycle 2.

## Task

- **Pairs:** forecast cycle c+1 from a model fitted on cycle c. A pair needs at least 4 valid PSA values in cycle c and at least 2 in cycle c+1.
- **Exclusions:** patients whose visit dates go backwards within a cycle (Bruchovsky 16 and 37).
- **Scoring:** as before, the forecast starts from cycle c+1's first PSA value and follows its recorded treatment schedule. Scored points are index 1 onward, and the measure is log-PSA RMSE.
- **Carrying capacity:** K comes from cycle c's PSA only.
- **Patients:** the same split as `hybrid_ode.md`.
  - **Development:** training and validation patients (43) give 90 pairs: 1→2, 2→3 and 3→4.
  - **Test, primary:** test patients' 2→3 pairs, 31 patients.
  - **Test, secondary:** test patients' 3→4 pairs, 18 patients.
  - **Leakage rule:** test patients' cycles 3 and 4 are used only in the one final evaluation.

## Models

- **SE, single exponential:** the existing baseline, fitted on cycle c. This is the model to beat.
- **LV, Lotka–Volterra:** fitted per patient on cycle c, as in `fit_ias_patient`.
- **ME, mixed-effects Lotka–Volterra**, after the time-varied mixed-effect generative Lotka–Volterra (tM-GLV) model cited for I²ADT in the founding paper.
  - **Fit:** as LV, with added residuals (log θᵢ − μᵢ)/σᵢ, one per fitted parameter, that pull each patient's parameters toward the population.
  - **Population values:** μ and σ are the mean and standard deviation of the log-parameters from training and validation patients' cycle-1 LV fits. These are inputs, not forecast targets.
- **HY, hybrid on LV:** the correction network of `hybrid_ode.md`, unchanged, trained on development pairs.
- **HM, hybrid on ME:** the same network, on the mixed-effects base.
- **ST, stack:** w × log(forecast of the better of HY and HM) + (1 − w) × log(SE).
  - **Which ODE:** the one with the lower out-of-fold mean RMSE.
  - **Weight:** w in 0, 0.05, …, 1, chosen to minimise out-of-fold mean RMSE on development pairs.

## Choosing one model, on development patients only

- **Cross-validation:** five folds by patient. A patient goes to fold floor(5 × u), where u is the first 8 hex digits of SHA-256(`"persephone-next-cycle-cv-v1:" + cohort + ":" + id`) / 16^8.
- **Neural models in each fold:**
  - **Training data:** the other folds' pairs.
  - **Early stopping:** on the 20% of those patients selected by the rule with the salt `"persephone-next-cycle-es-v1:"`.
  - **Settings:** one seed, and otherwise the training settings of `hybrid_ode.md` as amended: Adam, learning rate 3e-3, weight decay 1e-4, at most 200 epochs, patience 30.
- **Selection measure:** each patient's mean out-of-fold RMSE across their pairs, averaged over patients.
- **Selection rule:** among ME, HY, HM and ST, the model with the lowest selection measure is chosen. LV and SE are not candidates.
- **Final training:** the chosen model is refitted on all development pairs. A neural part is trained as a 5-seed ensemble, seeds 1 to 5, averaged in log-PSA, with early stopping on validation patients' pairs.

## Main result

- **Measure:** for each of the 31 test patients, the 2→3 log-PSA RMSE of the chosen model minus SE.
- **Estimate:** the mean, with a 95% bootstrap interval (10,000 resamples of patients, seed 42).
- **Also reported:** the two-sided Wilcoxon signed-rank test.

## What may be claimed

- **"Better than the single exponential"** only if the interval's upper end is below 0.
- **"Worse"** if its lower end is above 0.
- **Otherwise:** no difference is shown.

## Also reported

- **Chosen model against LV,** on the same patients.
- **Every model's test RMSE:** median, IQR, and wins and losses against SE. These are labelled as not used for selection.
- **The 3→4 pairs,** run the same way.
- **The cross-validation table** that made the choice.

## Run once

`scripts/run_next_cycle.py --final-test` writes `research/results/next_cycle/`, appends to its ledger, and refuses to run again.

## Limits known in advance

- **Small test set:** 31 test patients.
- **PSA only.**
- **Shared patients:** the same patients' earlier cycles were used for the cycle-2 test, so this tests a new endpoint, not new people.
- **Clinical meaning:** a better forecast says nothing about treatment benefit.
