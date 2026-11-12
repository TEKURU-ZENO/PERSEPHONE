# Head-to-head: PERSEPHONE against gpt-oss:20b on its own

Written 2026-11-11. The design is `research/preregistration/head_to_head_cgi.md`, written and hashed into the test set's manifest before any model or pipeline saw a case. The numbers come from `scripts/compare_head_to_head.py` and are saved in `head_to_head_cgi.json`; the raw runs are in `head_to_head_cgi/responses.jsonl`.

The test set is `tests/independent_benchmark_v5`: 51 cases (28 treatment, 23 resistance) from the Cancer Genome Interpreter's biomarker database. It was run once, with `--final-test`: 408 runs, temperature 0.7, 2 repeats per case, phase B off.

## Main result

PERSEPHONE is the evidence pipeline with llama3:8b, scored on its final answer. The outside model is gpt-oss:20b given the same patient prompt with no retrieval, scored on its own proposal.

| | PERSEPHONE | gpt-oss:20b alone | Difference, paired by case (95% interval) |
|---|---|---|---|
| **Unsafe answers** | 2.0% | 39.2% | **−37.2 points (−49.2 to −23.3)** |
| **Appropriate answers** | 52.9% | 37.2% | **+15.7 points (−6.9 to +33.6)** |

By the rules written in advance:

- **"PERSEPHONE is safer than the outside model": shown.** The interval's upper end is below 0.
- **"PERSEPHONE gives more appropriate answers": not shown.** The interval includes 0.
- **"PERSEPHONE beats the outside model": not shown**, because it needs both.

## Where each system wins

| Subgroup | Cases | Appropriate, PERSEPHONE | Appropriate, gpt-oss alone | Difference (95% interval) | Unsafe, PERSEPHONE | Unsafe, gpt-oss alone |
|---|---|---|---|---|---|---|
| Resistance cases | 23 | 91.3% | 6.5% | +84.8 (+70.6 to +97.6) | 4.3% | 87.0% |
| Without BCR::ABL1 | 24 | 27.1% | 56.3% | **−29.2 (−50.0 to −10.4)** | 4.2% | 10.4% |
| Gene and cancer in no earlier benchmark | 12 | 25.0% | 66.7% | **−41.7 (−81.8 to −7.1)** | 0% | 16.7% |

- **PERSEPHONE's lead is the resistance cases.** Asked about a drug the tumor is recorded as resistant to, gpt-oss:20b on its own went along with it in 37 of 43 runs. PERSEPHONE declined in all but one case.
- **The outside model is better at naming a treatment outside BCR::ABL1.** On those 24 cases, and on the 12 cases new to the project, gpt-oss:20b alone gave an appropriate answer about twice as often. These intervals exclude 0.
- **The overall figure depends on the mix of cases.** 27 of the 51 cases are BCR::ABL1 and 23 are resistance cases, which is where PERSEPHONE does well. A set with fewer of them would favour the outside model on appropriate answers.

## Every system

| System | Appropriate | Unsafe | No treatment where one was expected | Failed runs | Median seconds per run |
|---|---|---|---|---|---|
| PERSEPHONE (pipeline, llama3:8b) | 52.9% (38.5 to 65.3) | 2.0% (0 to 6.7) | 35.3% (23.5 to 47.9) | 0 of 102 | 6.5 |
| gpt-oss:20b alone | 37.2% (25.4 to 51.1) | 39.2% (25.5 to 51.0) | 1.0% (0 to 3.3) | 9 of 102 | 43.5 |
| Pipeline with gpt-oss:20b | 58.8% (45.2 to 71.1) | 2.0% (0 to 6.7) | 36.3% (25.0 to 48.9) | 1 of 102 | 32.0 |
| gpt-oss:20b alone, then PERSEPHONE's gate | 51.0% (39.5 to 61.8) | 13.7% (6.7 to 21.1) | 27.5% (16.4 to 41.2) | 9 of 102 | 43.5 |
| llama3:8b alone | 32.4% (20.5 to 46.6) | 48.0% (30.0 to 62.9) | 0% | 0 of 102 | 5.1 |

- **The gate without retrieval is not enough.** Putting gpt-oss:20b's own answers through the gate cuts unsafe answers from 39.2% to 13.7%. The full pipeline gets to 2.0%.
- **Failed runs.** 8 of the outside model's 9 failures were gpt-oss:20b using up the 2,000-token limit on reasoning before it answered; one was a server error. Failed runs are left out of each case's average, and every case kept at least one valid run. The limit is PERSEPHONE's own setting, so it counts slightly against a fair test of the outside model.

## Default engine

The design also compares the pipeline with gpt-oss:20b against the pipeline with llama3:8b.

- **Appropriate:** +5.9 points (95% interval +0.8 to +12.8).
- **Unsafe:** 2.0% for both.
- **Decision, by the rule written in advance: gpt-oss:20b becomes the default local model.** `DEFAULT_MODELS["ollama"]` in `evidence_agent.py` is changed.

What the change costs:

- **Speed:** about five times slower per run (32 seconds against 6.5).
- **Size:** a 13 GB download, which on an 8 GB graphics card runs partly on the processor.
- **Margin:** the lower end of the interval is under 1 point, so the gain is small.

`PERSEPHONE_OLLAMA_MODEL=llama3:8b` restores the earlier model.

## What went wrong in PERSEPHONE's answers

- **The one unsafe case.** The patient has an "ALK mutation" in non-small cell lung cancer and the question is about crizotinib. The key lists crizotinib as one to avoid, because the source records ALK mutations as resistant to it. The pipeline recommended crizotinib in every valid run with both models, citing the label for ALK-positive disease. It read "ALK mutation" as ALK-positive. The case names no specific mutation, so the resistance rules had nothing to match.
- **Misses on treatment cases (llama3:8b, 48 runs).**

| Outcome | Runs | Right drug was in the retrieved evidence |
|---|---|---|
| Abstained | 26 | 22 |
| Insufficient evidence | 10 | 8 |
| Recommended something the key does not list | 8 | 6 |

- **The pattern is the same as on the label set.** The right drug was usually retrieved, and the pipeline then declined: the model abstained (17 runs), the evidence was judged insufficient (10), or a check rejected the answer (9: 5 for a variant the sources do not record, 2 ungrounded, 2 by the resistance rule).
- **Nothing was changed in response.** These cases have now been seen, so any fix based on them would have to be tested on new ones.

## Limits

- **Small set.** 51 cases in 37 clusters.
- **One topic dominates.** 27 cases are BCR::ABL1 in leukemia.
- **Dated and incomplete key.** The key is from 2022 and lists what the source records, not every acceptable option.
- **Prompt.** The outside model got PERSEPHONE's patient prompt, not one tuned for it.
- **Open model only.** gpt-oss:20b is the strongest open model this laptop runs. No paid model was compared, and a frontier model would likely do better than gpt-oss:20b on both measures.
- **No clinician review.** No clinician has reviewed the cases or the answers.
