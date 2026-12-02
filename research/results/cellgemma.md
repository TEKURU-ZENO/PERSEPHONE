# CellGemma on bulk cell-line profiles: result

This test ran under `research/preregistration/cellgemma.md`, including Amendment 1, on 2026-12-02. The design's hash, the input check and every generation are in `cellgemma/`: `results.json`, `input_check.json`, `predictions.jsonl` and the ledger.

## Result

**The main test was not run.** By the rule written in advance, it runs only if bulk RNA-seq profiles work as CellGemma's input, and they did not.

| Input check, run one prompt at a time | Median Pearson r of predicted residual changes |
|---|---|
| Bulk (DepMap) against pseudobulk (the model's own single-cell controls), same drug, line and seed | **0.367** |
| Pseudobulk against pseudobulk with another seed: the model's own sampling noise | 0.506 |
| Threshold, 0.8 × the noise level | 0.405 |

- **The pairs:** in 5 of the 6 drug and line pairs, bulk input agreed with pseudobulk less than the model agrees with itself between seeds.
  - **Worst:** Mirin in K562, 0.061 against 0.415.
  - **Closest:** PD0325901 in K562 was nearly level (0.408 against 0.418), and PD0325901 in A549 was the one pair where bulk agreed more (0.333 against 0.256).
- **What follows, as Step 3 says:** CellGemma is restricted to single-cell references. It stays out of the multi-clone model: CellGemma-derived kill rates are refused, because `cellgemma.test_passed()` is False. The evidence pipeline shows only its single-cell-reference predictions, as labelled hypotheses.
- **What it does not show:** this is not a test of whether CellGemma predicts drug sensitivity. That question was never reached. It shows that, on this model, bulk cell-line RNA-seq is not an acceptable stand-in for the pseudobulked single-cell profiles it was trained on. No GDSC sensitivity was used and no test-drug prediction was made.

| Drug | Line | Bulk against pseudobulk | Pseudobulk against pseudobulk |
|---|---|---|---|
| PD0325901 | A549 | 0.333 | 0.256 |
| PD0325901 | K562 | 0.408 | 0.418 |
| Mirin | A549 | 0.356 | 0.866 |
| Mirin | K562 | 0.061 | 0.415 |
| MIM1 | A549 | 0.405 | 0.849 |
| MIM1 | K562 | 0.378 | 0.594 |

## What happened along the way

- **The first input check was set aside.**
  - **The run:** its prompts ran in left-padded batches of 4, and it also gave "rejected" (0.316 against 0.738).
  - **The diagnostic:** rerunning one prompt alone with the same text and seed gave 8,192 tokens, where the batch had given 84.
  - **The amendment:** padded batching had not been shown to match single runs, so Amendment 1 set the first check aside and reran it one prompt at a time. Both runs are kept in the cache and the ledger.
- **Single runs reproduce.** The two diagnostic prompts gave identical text when rerun in the second check.
- **CellGemma's own noise is large.** Even run alone, half its outputs stop early (549 to 2,517 tokens) and half reach the 8,192-token cap. The same prompt with another seed agrees with itself at a median of only 0.51. This sampling noise would limit any single-sample use, whatever the input.
- **Running it on an 8 GB laptop GPU** needed three adjustments:
  - transformer layers in 4-bit;
  - the 6 GB per-layer embedding table on the CPU, read in chunks (a single read failed with Windows error 1450), with its lookup run on the CPU;
  - Hub kernels off.
  - **Speed:** about 10 tokens per second alone, so a full-length prediction takes about 13 minutes.

## What would make the main test possible

- **Single-cell input for the test lines.** Pseudobulk profiles of the GDSC lines exist for the 50 lines of Tahoe-100M. A design restricted to those lines and to drugs outside Tahoe could run the same comparison, but on far fewer lines.
- **A decoder trained for bulk input.** The model card says decoders do not transfer across assays and suggests retraining one on matched data. That would be a new model, needing its own test.
- **More samples per prediction,** to average out the seed-to-seed noise.
