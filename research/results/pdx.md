# Tumour-volume forecasts across six cancer types (PDX): result

Run once on 2026-12-02, under `research/preregistration/pdx.md`. The design's and the data file's hashes are recorded in `pdx/results.json`, and the run is in `pdx/test_run_ledger.jsonl`.

## Main result

Forecasts of tumour volume up to day 90, from each curve's first three measurements, for 99 held-out tumour models (1,600 curves) of the Novartis PDX encyclopedia (Gao et al. 2015). No curve of a test model, under any drug, was used for training or selection.

| | Value |
|---|---|
| **RMSE in log(1 + mm³), stack minus last value, mean per tumour model** | **−0.122 (95% interval −0.145 to −0.099)** |
| Wilcoxon signed-rank, two-sided | p < 0.001 |
| Stack better, worse | 84 models, 15 models |

**By the rule written in advance, the stack forecasts tumour volume better than holding the last value.** It was better within each of the six cancer types:

| Cancer type | Test models | Stack minus last value | Better, worse |
|---|---|---|---|
| Breast | 15 | −0.162 (−0.204 to −0.109) | 14, 1 |
| Melanoma | 13 | −0.119 (−0.178 to −0.065) | 12, 1 |
| Colorectal | 20 | −0.169 (−0.213 to −0.126) | 19, 1 |
| Gastric | 22 | −0.097 (−0.155 to −0.037) | 16, 6 |
| NSCLC | 14 | −0.066 (−0.116 to −0.013) | 10, 4 |
| Pancreatic | 15 | −0.113 (−0.165 to −0.061) | 13, 2 |

**What was chosen:** cross-validation on 175 development models chose the stack: 0.7 × the hybrid on mixed-effects regression-and-growth, plus 0.3 × the last value.

| Out-of-fold mean | Last value | Single exp. | RG | ME | HR | HM | Stack |
|---|---|---|---|---|---|---|---|
| RMSE | 0.672 | 0.913 | 1.232 | 0.778 | 0.772 | 0.590 | 0.566 |

## Every model, test tumour models

| Model | Median RMSE (IQR) | Mean | Wins, losses against last value |
|---|---|---|---|
| **Last value (baseline)** | 0.630 (0.501 to 0.730) | 0.653 | |
| Single exponential | 0.823 (0.548 to 1.145) | 0.885 | 29, 70 |
| Regression and growth (RG) | 1.237 (0.826 to 1.491) | 1.175 | 13, 86 |
| Mixed-effects RG (ME) | 0.634 (0.502 to 0.890) | 0.734 | 37, 62 |
| Hybrid on RG (HR) | 0.685 (0.523 to 0.875) | 0.726 | 44, 55 |
| Hybrid on ME (HM) | 0.470 (0.403 to 0.644) | 0.544 | 76, 23 |
| **Stack** | 0.490 (0.399 to 0.602) | 0.530 | 84, 15 |

## The two descriptive questions

These were planned in advance as descriptions, not claims.

- **Does knowing the drug help? No; it hurt.** HR given the drug and cancer-type labels was worse than HR without them: +0.104 (+0.073 to +0.145), worse for 85 of 99 models. With 46 labels and 175 training models, the network appears to fit the training tumours' drug responses rather than learn anything that carries to new tumours. Treatment-aware forecasting needs another route, such as a drug-response prior from cell-line data, rather than labels alone.
- **Does it carry to an unseen cancer type? Not reliably.** HR without labels, trained without one type and scored on that type:
  - **Breast:** better (−0.099, −0.192 to −0.001).
  - **Melanoma, colorectal, gastric, NSCLC:** no difference shown.
  - **Pancreatic:** worse (+0.118, +0.029 to +0.201).

## What this shows, with the earlier results

- **Where the recipe works:** a mechanistic curve, pulled toward the population, with a learned correction and stacked with a baseline. That beat the simplest baseline here, across six cancer types, and on prostate PSA (`next_cycle.md`).
- **Where it does not:** on human lung and bladder lesion diameters (`tumor_size.md`). There, measurements six weeks apart and mostly stable lesions leave the last value hard to beat.
- **What differs between the two:** dense, fast-changing curves give the correction something to learn. Sparse, slow ones do not.
- **The mixed-effects base does most of the work.** HM is far ahead of HR in both tumour-size tests. Pulling each fit toward the population matters more than the network.

## Limits

- **Mice, not patients:** the tumours are human, but they grow in mice; dosing and timing are not clinical.
- **One mouse per model and treatment,** so there are no replicates.
- **No genomics in the model.**
- **Curves are short:** a median of about 38 days.
- **Clinical meaning:** none on its own.
