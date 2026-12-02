# Next-cycle PSA forecasts against the single exponential: result

Run once on 2026-11-16, under `research/preregistration/next_cycle.md`. The design's hash is recorded in `next_cycle/results.json` and the run is in `next_cycle/test_run_ledger.jsonl`.

## Main result

Cycle-3 PSA forecasts from cycle 2, for 31 held-out patients from the Bruchovsky and Shaw cohorts. No model in this project had scored these patients' cycle 3 or cycle 4 before this run.

| | Value |
|---|---|
| **Log-PSA RMSE, stack minus single exponential, mean per patient** | **−0.446 (95% interval −0.843 to −0.092)** |
| Wilcoxon signed-rank, two-sided | p = 0.073 |
| Stack better, worse | 18 patients, 13 patients |

**By the rule written in advance, the stack forecasts cycle 3 better than the single exponential:** the interval's upper end is below 0.

**How strong this is:** the mean improved, but the stack won for only 18 of 31 patients and the rank test does not reach 0.05. The gain comes from large improvements in the patients the single exponential forecasts worst, not from a small improvement in everyone.

## The model, chosen before the test

The stack is 0.75 × log(hybrid on mixed-effects Lotka–Volterra) + 0.25 × log(single exponential). It was chosen by five-fold cross-validation on 43 development patients (90 pairs), as the candidate with the lowest out-of-fold RMSE.

| Model | Out-of-fold RMSE, mean per patient |
|---|---|
| Single exponential (SE) | 1.89 |
| Lotka–Volterra (LV) | 1.63 |
| Mixed-effects Lotka–Volterra (ME) | 1.63 |
| Hybrid on LV (HY) | 1.38 |
| Hybrid on ME (HM) | 1.38 |
| **Stack (ST)** | **1.28** |

## Every model, test patients

These were not used for selection.

**Cycle 3 from cycle 2, 31 patients**

| Model | Median log-PSA RMSE (IQR) | Mean | Wins, losses against SE | Wilcoxon p |
|---|---|---|---|---|
| Single exponential | 1.62 (0.76 to 2.10) | 1.81 | | |
| Lotka–Volterra | 1.59 (0.98 to 2.16) | 1.70 | 13, 18 | 0.88 |
| Mixed-effects LV | 1.56 (1.10 to 2.16) | 1.69 | 13, 18 | 0.74 |
| Hybrid on LV | 1.27 (0.99 to 1.55) | 1.45 | 16, 15 | 0.23 |
| Hybrid on ME | 1.38 (0.86 to 1.72) | 1.42 | 16, 15 | 0.22 |
| **Stack** | 1.39 (0.85 to 1.59) | 1.36 | 18, 13 | 0.073 |

**Cycle 4 from cycle 3, 18 patients (secondary)**

| Model | Median log-PSA RMSE (IQR) | Mean | Wins, losses against SE | Wilcoxon p |
|---|---|---|---|---|
| Single exponential | 1.43 (0.89 to 2.12) | 1.71 | | |
| Lotka–Volterra | 1.29 (1.10 to 1.73) | 1.47 | 11, 7 | 0.42 |
| Mixed-effects LV | 1.25 (1.09 to 1.72) | 1.48 | 9, 9 | 0.47 |
| Hybrid on LV | 0.87 (0.55 to 1.45) | 1.08 | 15, 3 | 0.001 |
| Hybrid on ME | 1.02 (0.54 to 1.48) | 1.16 | 15, 3 | <0.001 |
| **Stack** | 0.91 (0.65 to 1.49) | 1.21 | 15, 3 | <0.001 |

- **Stack minus SE, cycle 4:** −0.500 (−0.843 to −0.226).
- **Stack minus LV:** −0.342 (−0.582 to −0.132) on cycle 3, with 24 wins and 7 losses; −0.258 (−0.427 to −0.105) on cycle 4.

## What each part contributed

- **The learned correction did most of the work.** Both hybrids have clearly lower error than their Lotka–Volterra bases, on both endpoints.
- **Mixed effects alone did little.** ME and LV are nearly the same. Two of the five population spreads were close to zero, so those parameters were in effect fixed at the population value.
- **Stacking helped the mean on cycle 3** (1.36 against 1.42 and 1.45 for the hybrids) but not on cycle 4, where the plain hybrid on LV had the lowest error. That comparison was not planned, so it is a description, not a finding.

## Run notes

- **An aborted first cross-validation:** the first attempt ran out of memory while starting its worker processes, before any network was trained or any forecast scored. It was rerun with five processes at a time; nothing in the design changed.
- **Development pairs:** restricted to cycles 1→2, 2→3 and 3→4, the 90 pairs the design names. The data also hold 11 later-cycle pairs, which were not used.
- **Final training:** 79 pairs for fitting and 11 from the 6 validation patients for early stopping. The trained networks are saved as `next_cycle/final_models.pt`.

## What this does and does not show

- **Shown:** on a new endpoint, a population-trained hybrid stacked with the single exponential has lower mean forecast error than the single exponential alone, on patients it was not trained on.
- **Not shown:**
  - that it is better for most patients (18 of 31 on the main endpoint)
  - anything about mechanism
  - anything about treatment benefit
- **Limits:**
  - There are 31 test patients, and 18 for cycle 4.
  - PSA is the only measurement.
  - These are the same patients whose cycle 2 was used in the earlier test, so this is a new endpoint and not new people.
  - Errors stay large: a log-PSA RMSE of 1.4 is about a fourfold error in PSA.
