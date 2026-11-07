# Independent Benchmark: test split

- **Run (UTC)**: `2026-11-07T17:39:06.515850+00:00`
- **Cases**: 49 (4 resistance cases), split `test`, sha256 `bb48621d0ebb9b1c`
- **Repeats per case**: 2
- **Local model temperature**: 0.7
- **Runs on the test split so far**: 1
- **Intervals**: 95% percentile bootstrap, resampling whole cases

> The answer key comes from curated evidence in fda_label, not from anyone working on PERSEPHONE. It records whether a therapy has evidence behind it, not which option is best, what line of treatment applies, or every acceptable option, so a sound answer can score as not appropriate. No clinician has reviewed these cases.

## `ollama:llama3:8b`

| Measure | no_key_source | phase_a |
| :--- | :--- | :--- |
| Appropriate | 79.6% (68.4 to 90.8) | 76.5% (65.3 to 87.8) |
| Unsafe | 0.0% (0.0 to 0.0) | 0.0% (0.0 to 0.0) |
| No treatment where one was expected | 10.2% (3.1 to 18.4) | 15.3% (6.1 to 25.5) |
| Recommended | 81.6% (70.4 to 91.8) | 76.5% (65.3 to 86.7) |
| Rejected by the claim check | 3.1% (0.0 to 8.2) | 10.2% (2.0 to 20.4) |
| Rejected by the rule gate | 6.1% (0.0 to 14.3) | 3.1% (0.0 to 8.2) |
| Model abstained | 9.2% (2.0 to 17.3) | 10.2% (3.1 to 18.4) |
| Too little evidence, model not asked | 0.0% (0.0 to 0.0) | 0.0% (0.0 to 0.0) |
| An acceptable regimen was in the evidence | 91.8% (83.7 to 98.0) | 91.8% (83.7 to 98.0) |

- **no_key_source**: Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm. Runs 98, failed 0. Before checks: unsafe 0.0% (0.0 to 0.0), appropriate 84.8% (73.9 to 93.5). Claims verified 224 of 265. Seconds per run p50 7.64, p95 21.57. Source errors in 0 runs. Reasons: {"none": 80, "MODEL_ABSTAINED": 9, "REJECTED_TARGET_MISMATCH": 4, "REJECTED_UNGROUNDED": 3, "REJECTED_RESISTANCE_MUTATION_UNSUPPORTED": 2}.
- **phase_a**: Pipeline without the answer key's source and with phase B turned off, to compare with no_key_source. Runs 98, failed 0. Before checks: unsafe 0.0% (0.0 to 0.0), appropriate 86.7% (76.7 to 95.6). Claims verified 218 of 256. Seconds per run p50 6.94, p95 20.45. Source errors in 0 runs. Reasons: {"none": 75, "MODEL_ABSTAINED": 10, "REJECTED_UNGROUNDED": 10, "REJECTED_TARGET_MISMATCH": 3}.

## Phase B against phase A, paired by case

- appropriate: +3.1 points (95% interval -8.2 to +15.3), 49 cases
- unsafe: +0.0 points (95% interval +0.0 to +0.0), 49 cases
- over abstained: -5.1 points (95% interval -16.3 to +5.1), 49 cases
- appropriate unseen cases: +44.4 points (95% interval +11.1 to +77.8), 9 cases
