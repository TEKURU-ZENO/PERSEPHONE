# Hybrid neural ODE against Lotka–Volterra: cycle-2 PSA forecasts

Written on 2026-11-12, before any hybrid model has been trained or run. The analysis script records this file's SHA-256 with its results.

## Question

The founding paper proposes neural differential equations for temporal cancer evolution (layer 5). This test asks whether adding a learned correction term to the Lotka–Volterra model forecasts a patient's second intermittent androgen suppression cycle better than Lotka–Volterra alone, on patients the correction never saw.

## Data

- **Source:** the Bruchovsky and Shaw intermittent androgen suppression cohorts in `data/ias_bruchovsky` (90 patients).
- **Eligibility:** the existing benchmark's rule (`benchmark_ias.py`): at least 4 valid PSA values in cycle 1 and at least 2 in cycle 2. This gives about 85 patients.
- **Already seen:** Lotka–Volterra's per-patient results on this task are in `research/results/ias_benchmark_summary.json`. The hybrid's results are not known to anyone.

## Split

- **Test set:** a patient goes to test when the first 8 hex digits of SHA-256(`"persephone-hybrid-ode-v1:" + cohort + ":" + patient_id`), read as a fraction of 16^8, are below 0.40. Everyone else trains.
- **Inner validation:** within training, a patient is used for early stopping when the same rule with the salt `"persephone-hybrid-ode-val-v1:"` gives a fraction below 0.20.
- **Leakage rule:** test patients are used only for the one final evaluation.

## Both models

- **Lotka–Volterra parameters,** per patient, from cycle 1 only. The existing fit is used: `fit_ias_patient`, 15 restarts, seed 42, resistant fraction fixed at 0.01, resistant kill rate 0.
- **Carrying capacity K** = max(200, 2.5 × the highest cycle-1 PSA), the same for both models. The existing benchmark took K from cycle-2 PSA, which leaks the outcome into the forecast. It is not used here, and the number of patients where the two differ is reported.
- **Forecast:** cycle 2, starting from its first PSA value and following its recorded on/off treatment schedule.
- **Scored points:** the cycle-2 values after the first (index 1 onward), as in the existing benchmark.

## Hybrid model

**Equations.** The patient's own Lotka–Volterra right-hand side, plus a correction shared by all patients:

- dS/dt = LV_S + 0.05 · S · N(z)₁
- dR/dt = LV_R + 0.05 · R · N(z)₂

**The network N.** A multilayer perceptron with layers 4 → 16 → 16 → 2, tanh activations and a tanh output, so each correction is at most ±0.05 per day.

**Inputs z:**

- log(1+S)/5
- log(1+R)/5
- treatment on or off
- days since the last treatment change / 365

**Integration.** Fixed-step RK4 with a step of 0.5 days. Before any training, a check confirms that with the correction switched off this integrator matches the existing Lotka–Volterra simulator: the median absolute log difference at the scored points must be below 0.01.

**Training:**

- **Loss:** mean squared log-PSA error on the scored cycle-2 points of training patients.
- **Optimiser:** Adam, learning rate 1e-3, weight decay 1e-4.
- **Length:** at most 400 epochs, stopping when inner-validation mean RMSE has not improved for 40 epochs.
- **Ensemble:** five networks (seeds 1 to 5), whose forecasts are averaged in log-PSA.

### Amendment, 2026-11-12, before any training run

- **Why:** a timing check on three training patients showed that one full-batch training step takes about 15 seconds. The longest cycle 2 needs nearly 2,000 half-day RK4 steps, and per-step overhead dominates. The original budget would take about 10 hours.
- **What changed:** before any model was trained and before any forecast of any kind was scored, the budget became at most 200 epochs, patience 30 and learning rate 3e-3. The five ensemble members train in parallel processes.
- **What did not change:** the step size, the network, the split, the measures and the claim rules.
- **Data-entry exclusion:** a development run on training patients found visit dates that go backwards within a cycle, and such patients are now excluded and named in the results. No forecast had been scored when this was added. Two patients are affected:
  - **Bruchovsky 37:** the first cycle-2 visit is dated after all the others. The existing benchmark failed on this patient and left it out silently.
  - **Bruchovsky 16:** a 1997 visit is filed among the 1995 cycle-1 visits. The existing benchmark kept this patient, with a corrupted cycle-1 schedule.

  This leaves 84 eligible patients, against the existing benchmark's 85.

## Main result

- **Measure:** for each test patient, log-PSA RMSE on the scored cycle-2 points, hybrid minus Lotka–Volterra.
- **Estimate:** the mean over test patients, with a 95% bootstrap interval (10,000 resamples of patients, seed 42).
- **Also reported:** the two-sided Wilcoxon signed-rank test.

## What may be claimed

- **"The hybrid forecasts cycle 2 better than Lotka–Volterra"** only if the interval's upper end is below 0.
- **"The hybrid forecasts worse"** if its lower end is above 0.
- **Otherwise:** no difference is shown.

## Also reported

- **Per model, on test patients:** median and IQR of log-PSA RMSE for the hybrid, Lotka–Volterra, last value carried forward and single exponential.
- **Hybrid against each baseline:** wins, losses and Wilcoxon p.
- **Other measures:** peak-PSA error and time-to-nadir error.
- **Size of the correction:** its average size, as a share of the Lotka–Volterra per-capita rates. This shows how far the network moved the dynamics.
- **Training curve:** training and inner-validation loss by epoch.

## Run once

- **Ledger:** `scripts/run_hybrid_ode.py` writes `research/results/hybrid_ode/` and appends to its ledger.
- **No re-running:** it refuses to run the test again once results exist.
- **Development:** before the test, development runs may use training patients only (`--dev`), which never loads test-set PSA.

## Limits known in advance

- **Small test set:** about 34 patients, so only large differences can be shown.
- **PSA only:** PSA is the only measurement, and the Lotka–Volterra parameters are not identifiable from it.
- **What the network learns:** a population-level correction to Lotka–Volterra's errors, not a mechanism. A better forecast would not show that any treatment schedule helps a patient.
