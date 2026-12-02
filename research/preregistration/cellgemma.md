# CellGemma: does a cell-response model rank drug sensitivity on unseen drugs?

Written on 2026-12-02, before any CellGemma prediction for a GDSC drug or a DepMap cell line was generated and before any sensitivity was scored. The analysis script records this file's SHA-256 with its results.

What had been looked at:
- **Counts:** how many drugs and cell lines survive each join.
- **Throughput:** the model card's own example (panobinostat on the bundled A549 control cells), run to measure speed. These outputs are in the cache as `task: probe`.

## The question

For drugs held out from the baseline's training, does a score from CellGemma's predicted expression change rank cell lines by sensitivity better than a baseline that knows only the drug's targets and the cell line's mutations?

The test is run because CellGemma would feed kill-rate priors into the multi-clone model (`simulation/egfr_clones.py`). That use is allowed only if this test says "better".

## Model and settings

- **Model:** `google/cellgemma-e4b` at revision `6212145e0131d3744171739ea5232afc6aaa7c76`. Each weight shard's SHA-256 is recorded in `cell_response/cellgemma.py` and was checked after download.
- **Prompt:** exactly as the model card gives it, with temperature 0.7, at most 8,192 new tokens, and the `tahoe` ExpressionDecoder.
- **Hardware deviation:** the card runs bf16 on a larger GPU. Here, on an 8 GB laptop GPU:
  - transformer layers: 4-bit NF4;
  - token embedding: bf16 on the GPU;
  - per-layer embedding table: bf16 on the CPU.
- **Batching:** prompts run 4 at a time, left-padded, one seed per batch. Batch membership and seeds are fixed below.
- **Perturbation text:** `Drug name`, `Drug SMILES` and `Concentration: 0.5 uM` for every drug. 0.5 µM is a dose used in Tahoe-100M; GDSC's own doses vary by drug.

## Data

- **Viability:** GDSC2 release 8.4, fitted dose response (`GDSC2_fitted_dose_response_24Jul22.csv`, SHA-256 `9d6dc82b…eae2a`).
  - **Outcome:** sensitivity = −LN_IC50.
  - **Duplicate drug names:** a name screened under two IDs keeps the ID tested on more cell lines.
- **Baseline expression (CellGemma's input):** DepMap 24Q4 RSEM expected counts (MD5 `0cf3ab58…bc15ccb`), each line's default RNA profile.
  - **Processing:** restricted to the `tahoe` decoder's 19,720 genes, scaled to sum to 1,543 (the total every bundled Tahoe control has), then log1p.
  - **Join:** to GDSC through the Sanger model ID.
- **Mutations (baseline input):** GDSC binary genetic features (`GF_PANCAN_nomedia_mobem.csv`): 270 gene mutations, copy-number regions and MSI status. Tissue is not used.
- **SMILES:** Tahoe-100M drug metadata where the drug is there (30 drugs), otherwise PubChem by name (`data/gdsc/pubchem_smiles.json`, SHA-256 `430deffa…86fcf`). 229 of 286 drugs resolved; the other 57 are left out.
- **Proliferation genes:** the union of MSigDB hallmarks `HALLMARK_E2F_TARGETS` and `HALLMARK_G2M_CHECKPOINT`, release 2023.2 (327 genes).
- **Eligible cell lines:** in GDSC2 with both a DepMap RNA profile and genetic features (711 lines).

## Step 3 first: are bulk profiles acceptable input?

CellGemma was trained on pseudobulked single-cell profiles. Cell lines here are bulk RNA-seq, so this is checked before the main test.

- **Lines:** A549 and K562, the two lines whose single-cell controls ship with the model.
- **Inputs per line:**
  - **Bulk:** the DepMap profile (A549 `PR-Em6pVT`, K562 `PR-jYCMWD`).
  - **Pseudobulk:** the mean of the model's 100 bundled control profiles for that line, on the count scale. They are mapped by gene symbol onto the `tahoe` genes and scaled to 1,543. The K562 controls come from a CRISPRi screen.
- **Drugs:** the 3 training-split drugs with SMILES and the lowest hash under `"persephone-cellgemma-check-v1:"`.
- **Runs per drug and line:** bulk (batch seed A), pseudobulk (seed A), pseudobulk again (seed B), giving 18 predictions.
- **Measure:** the Pearson r between two predicted residual vectors, over the genes either one changes.
  - **Bulk against pseudobulk:** r_bp, same seed.
  - **Pseudobulk against itself with another seed:** r_pp, the model's own sampling noise.
- **Rule:** bulk input is accepted if the median r_bp ≥ 0.8 × the median r_pp.
  - **If accepted:** the main test runs as written.
  - **If not:** the main test is not run. The result is reported as "bulk input disagrees; CellGemma restricted to single-cell references", and CellGemma stays out of the twin.

## Main test

- **Split by drug:** a drug is held out if u < 0.30, where u is the first 8 hex digits of SHA-256(`"persephone-cellgemma-v1:" + drug name`) / 16^8.
- **Baseline training:** every other drug with SMILES and a putative target.
- **Test drugs:** the 16 held-out drugs that have SMILES, a putative target and at least 10 eligible tested lines, with the lowest hash under `"persephone-cellgemma-pick-v1:"`.
- **Lines per drug:** 10 eligible lines tested with that drug, by the lowest hash under `"persephone-cellgemma-lines-v1:" + drug + ":" + line`.
- **Predictions:** one per drug and line, giving 160.
  - **Batches:** in batches of 4 in (drug, line) order, with batch seed 2000 + batch index.
- **CellGemma's score:** −(mean predicted log-fold change over the proliferation genes). A larger predicted fall in proliferation means "more sensitive".
- **Baseline's score:** a ridge regression predicting within-drug z-scored sensitivity.
  - **Features:** any of the drug's targets mutated; in a gained region; in a lost region; MSI; and the line's 270 mutation flags.
  - **Training data:** all eligible lines of the training drugs.
  - **Ridge strength:** chosen from 0.1, 1, 10, 100, 1000 by 5-fold cross-validation by drug, among training drugs (salt `"persephone-cellgemma-cv-v1:"`).
- **Per drug:** the Spearman ρ between each score and observed sensitivity over its 10 lines. ρ is 0 if a score is constant.

## Main result

- **Measure:** the mean over test drugs of ρ(CellGemma) − ρ(baseline).
- **Estimate:** with a 95% bootstrap interval (10,000 resamples of drugs, seed 42), and the two-sided Wilcoxon signed-rank test.
- **Claims:**
  - **"Better than the baseline"** only if the interval's lower end is above 0.
  - **"Worse"** if its upper end is below 0.
  - **Otherwise:** no difference is shown.
- **Gate:** only "better" opens the use of CellGemma-derived kill rates (`cellgemma.test_passed()`).

## Also reported, as descriptions

- **Each score's mean ρ alone,** with its interval.
- **Drugs CellGemma has not seen:** the same difference for test drugs absent from Tahoe-100M. CellGemma may still have seen them in LINCS L1000; that list was not checked.
- **A combination:** the sum of the two z-scored scores.
- **The input check's numbers.**

## Run once

- **Generation:** `scripts/run_cellgemma.py --input-check` and `--generate` fill the cache. Generation resumes from the cache if stopped.
- **Scoring:** `--final-test` scores from the cache, writes `research/results/cellgemma/results.json`, appends to the ledger, and refuses to run again.

## Limits known in advance

- **Small:** 16 drugs of 10 lines each. Spearman over 10 lines is noisy, so "no difference shown" would be weak evidence either way.
- **One sample per prediction,** at temperature 0.7.
- **One concentration for every drug,** not GDSC's dose ranges.
- **Proliferation as the viability proxy:** a drug that kills without slowing the cell cycle first may be missed.
- **Quantised model, run in batches:** close to the published model, not identical to it.
- **Cell lines,** not patients.

## Amendment 1 (2026-12-02, after the first input check and before any test-drug prediction or any use of GDSC sensitivities)

- **What happened:** the first input check ran its 18 prompts in left-padded batches of 4. It gave "rejected": median r 0.316 for bulk against pseudobulk, against 0.738 for pseudobulk against itself.
- **Why it is set aside:** many outputs stopped early, and some looked degenerate. Two of its prompts were rerun one at a time with the same text (checked by hash) and seed:
  - PD0325901 / A549 / pseudobulk: 1,003 tokens alone against 966 batched (similar).
  - Mirin / K562 / bulk: 8,192 tokens alone against 84 batched.
- **The consequence:** padded batching has not been shown to reproduce single-prompt generation. The first check's verdict is therefore not a finding about CellGemma, and it is set aside as invalid. Its predictions stay in the cache (task `input_check`) and its result is kept as `input_check_v1_set_aside.json`. The two single runs are in the cache as task `diagnostic`.
- **Change 1, the input check:** rerun with every prompt generated alone, with no padding and with the same seeds. It is recorded as task `input_check_v2`. The drugs, inputs and rule are unchanged.
- **Change 2, the main test:** prompts may be batched only when their token lengths are identical, so no padding is ever added. Any other prompt runs alone. Batches are formed within each drug, in line order, with seed 2000 + batch index as before. Equal-length batches are the condition under which the earlier probe batch (4 prompts, no padding) matched single runs: all reached 8,192 tokens.
- **Nothing else changes.**
