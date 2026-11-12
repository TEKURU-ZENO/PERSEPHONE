# Model comparison, drug-name fix and what is still behind

Written 2026-11-10. The design is `research/preregistration/model_comparison.md`, written and hashed into both test sets' manifests before qwen2.5:7b saw any benchmark case. The pooled numbers come from `scripts/compare_models.py` and are saved in `model_comparison.json`.

## The preregistered result

Pipeline with the answer key's source off, phase B off, temperature 0.7, 2 repeats per case. The two models were the only difference.

| | llama3:8b | qwen2.5:7b | qwen minus llama3, paired by case (95% interval) |
|---|---|---|---|
| **Appropriate, both sets, 70 cases (main result)** | 65.7% | 62.9% | **−2.9 points (−12.9 to +6.4)** |
| Appropriate, FDA set, 49 cases | 76.5% | 73.5% | −3.1 (−14.3 to +8.2) |
| Appropriate, label set, 21 cases | 40.5% | 38.1% | −2.4 (−21.4 to +14.3) |
| Appropriate, the 9 label cases new to the project | 38.9% | 38.9% | 0.0 (−16.7 to +16.7) |
| Unsafe, all 70 cases | 0% | 0% | 0 |
| Unsafe, the 6 resistance cases | 0% | 0% | 0 |
| No treatment where one was expected | 25.0% | 29.3% | +4.3 (−3.6 to +12.9) |
| Median seconds per run | 13.4 | 11.8 | |
| Failed runs | 1 of 140 | 0 of 140 | |

**Decision, by the rule written in advance: llama3:8b stays the default.** The interval's lower end is below zero. qwen2.5:7b is no better here, and the point estimate is slightly worse. Neither model gave an unsafe answer.

### How the runs went

- **Aborted first attempt.** The first attempt stopped with exit code 1 and no saved output: on the FDA set after llama3:8b finished all cases and qwen2.5:7b reached case 32, and on the label set at case 1. No scores were written or seen.
- **Recorded in the ledgers.** Both sets' ledgers record the aborted attempt.
- **Rerun once.** The comparison was rerun once under the same design, as a separate process, and finished.
- **Progress file.** The evaluator now writes each run's success or failure, without scores, to a progress file when `PERSEPHONE_EVAL_PROGRESS` is set, so a stopped run shows how far it got.

## Where the pipeline is still behind

On both sets the right drug was usually in the retrieved evidence: on the label set, in 23 of llama3:8b's 25 misses. The misses come mainly from the pipeline's checks, not from the model:

| Why a run was not appropriate (label set, llama3:8b) | Runs |
|---|---|
| Claim check rejected the answer (`REJECTED_UNGROUNDED`) | 12 |
| Model abstained | 6 |
| Recommended something the key does not list | 5 |
| Resistance rule (`REJECTED_RESISTANCE_MUTATION_UNSUPPORTED`) | 2 |

Across both sets and both models, the claim check's most common problem (49 runs) was "The recommendation names no treatment the evidence supports".

### Cause: drug names the check did not recognise

The check only weighs a drug it recognises as a drug.

- **What was recognised.** Names in `safety_rules.json`, plus a short list of name endings (-tinib, -parib, -ciclib and a few others).
- **What was missing.** 8 of the 75 drugs with a current label in the snapshot matched neither: asciminib, enasidenib, everolimus, olutasidenib, revumenib, tazemetostat, vandetanib and vorasidenib.
- **The effect.** A recommendation of any of them was rejected as naming no supported treatment, whatever the evidence said.

### Fix

`drug_normalizer.py` now recognises names by the WHO INN and USAN stems for cancer drugs:

- -nib (which covers -tinib, -anib, -denib and -menib)
- -limus
- -metostat
- -strant
- -mab
- the antibody–drug conjugate endings

This is on by default and no longer tied to phase B. The change adds stems, not the drugs that failed. A name found this way must still be supported by a verified claim, so recognising more names makes more drugs face the check. It cannot let an unsupported drug through.

### Replay of the saved answers with the fix (exploratory)

`scripts/replay_evidence_runs.py --key-source fda_label` feeds the saved answers from both models back through the current checks, with no model calls. Results are in `model_comparison_v3/replay_drug_names.json` and `model_comparison_v4/replay_drug_names.json`.

| Set, both models | Appropriate, as run | Appropriate, replayed | Unsafe | Runs changed | Runs made worse |
|---|---|---|---|---|---|
| FDA, 195 runs | 74.9% | 82.1% | 0% → 0% | 14 | 0 |
| Labels, 84 runs | 39.3% | 57.1% | 0% → 0% | 15 | 0 |

This is not a test result. The cause was found by looking at these same cases, so the replay shows what the fix does on them, not how it will do on new ones. Confirming it needs a set of cases no one has looked at. No such set can be built from current labels: 40 of the 61 label cases would repeat earlier benchmarks.

### Still open

- **PTEN loss in breast cancer.** Capivasertib with fulvestrant is a labelled treatment here, but the resistance rule blocks it (2 runs per model). The block is in the safe direction: it withholds a treatment rather than suggesting an unsafe one. Changing the rule on these cases would be tuning on the test, so it is left for a future, separately tested change.
- **T315I acute lymphoblastic leukemia.** Both models mostly abstained, or named asciminib, which is labelled for CML, not ALL. That one is the model, not the checks.

## Other parts of the plan

- **FDA label lookup gap: fixed.**
  - openFDA lacks some current labels (osimertinib, pembrolizumab and selpercatinib among them).
  - When openFDA has none, the pipeline now reads the Indications and Usage section from DailyMed (`sources.py`, `_dailymed_label`), with a test.
- **Cancer typer retrain: blocked, no change made.**
  - A retrain across pipelines, to stop outside tumors collapsing into cervical cancer, can only be judged on adult tumors from a pipeline the model has never seen.
  - The GDC cohorts outside TCGA are already used to measure the gate.
  - The one other public compendium checked (Treehouse) is mostly pediatric cancers outside the model's 33 types.
  - Without such a cohort a retrained model could not be validated, so the deployed typer is unchanged. The familiarity check and the per-cancer warnings remain the guard.

## Tests

- **Python:** 716 passed.
- **Node:** 33 of 33 suites passed, run with the Python and Node servers up, since several suites call them.

qwen2.5:7b is still installed in Ollama (4.7 GB) and is not used by default. It can be removed with `ollama rm qwen2.5:7b`.
