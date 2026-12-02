# Hybrid neural ODE against Lotka–Volterra: result

Run once on 2026-11-12, under `research/preregistration/hybrid_ode.md`. The design's hash is recorded in `hybrid_ode/results.json` and the run is in the ledger.

## Main result

Cycle-2 PSA forecasts for 41 held-out patients from the Bruchovsky and Shaw cohorts. The correction network was trained on 37 other patients, with 6 more used for early stopping.

| | Value |
|---|---|
| **Log-PSA RMSE, hybrid minus Lotka–Volterra, mean per patient** | **−0.131 (95% interval −0.203 to −0.062)** |
| Wilcoxon signed-rank, two-sided | p = 0.0027 |
| Hybrid better, worse | 28 patients, 13 patients |

**By the rule written in advance, the hybrid forecasts cycle 2 better than Lotka–Volterra:** the interval's upper end is below 0.

## Every model, test patients

| Model | Median log-PSA RMSE (IQR) | Hybrid wins, losses | Wilcoxon p |
|---|---|---|---|
| Hybrid | 1.40 (0.95 to 2.04) | | |
| Lotka–Volterra | 1.49 (1.07 to 2.35) | 28, 13 | 0.003 |
| Single exponential | 1.68 (1.15 to 2.31) | 22, 19 | 0.25 |
| Last value carried forward | 2.30 (1.78 to 3.04) | 36, 5 | <0.001 |

- **Against the single exponential:** the hybrid is not shown to beat this simplest baseline. Lotka–Volterra had not beaten it either, on the earlier benchmark.
- **Size of the correction:** about 0.0075 per day on average, roughly 35% of the patients' Lotka–Volterra growth rates. That is large enough that the network is changing the dynamics, not just fine-tuning them.

## Data decisions, all made before any forecast was scored

- **Two patients excluded for out-of-order visit dates:**
  - **Bruchovsky 37:** a cycle-2 visit is dated after all the others. The old benchmark crashed on this patient and dropped it silently.
  - **Bruchovsky 16:** a 1997 visit is filed among the 1995 cycle-1 visits. The old benchmark kept this patient, with a corrupted schedule.
- **Carrying capacity from cycle 1 only:** both models set K from cycle-1 PSA. The old benchmark set it from the cycle-2 values being forecast; that changed K for 4 of the 84 patients.
- **Integrator check:** with the correction off, the half-day RK4 grid matched the existing simulator. The median difference was 0, but the largest single difference was about 1 log unit, at treatment switches that fall between grid points.
- **Training budget:** reduced before any training, for compute time, as recorded in the design's amendment.

## What this does and does not show

- **Shown:** a population-learned correction makes Lotka–Volterra's cycle-2 PSA forecasts more accurate on patients it never saw.
- **Not shown:**
  - that it beats the single-exponential baseline
  - anything about mechanism
  - anything about treatment benefit
- **Limits:**
  - PSA is the only measurement.
  - There are 41 test patients.
  - The early-stopping set was 6 patients.
  - One seed stopped late (108 epochs, against 32 to 37 for the others).
