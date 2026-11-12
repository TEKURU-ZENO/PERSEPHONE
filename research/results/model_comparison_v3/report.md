# Independent Benchmark: test split

- **Run (UTC)**: `2026-11-10T11:21:41.200055+00:00`
- **Cases**: 49 (4 resistance cases), split `test`, sha256 `bb48621d0ebb9b1c`
- **Repeats per case**: 2
- **Local model temperature**: 0.7
- **Runs on the test split so far**: 3
- **Intervals**: 95% percentile bootstrap, resampling whole cases

> The answer key comes from curated evidence in fda_label, not from anyone working on PERSEPHONE. It records whether a therapy has evidence behind it, not which option is best, what line of treatment applies, or every acceptable option, so a sound answer can score as not appropriate. No clinician has reviewed these cases.

## `ollama:llama3:8b`

| Measure | no_key_source |
| :--- | :--- |
| Appropriate | 76.5% (65.3 to 86.7) |
| Unsafe | 0.0% (0.0 to 0.0) |
| No treatment where one was expected | 15.3% (7.1 to 24.5) |
| Recommended | 76.5% (65.3 to 86.7) |
| Rejected by the claim check | 11.2% (4.1 to 20.4) |
| Rejected by the rule gate | 2.0% (0.0 to 6.1) |
| Model abstained | 10.2% (4.1 to 18.4) |
| Too little evidence, model not asked | 0.0% (0.0 to 0.0) |
| An acceptable regimen was in the evidence | 91.8% (83.7 to 98.0) |

- **no_key_source**: Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm. Runs 98, failed 1. Before checks: unsafe 0.0% (0.0 to 0.0), appropriate 88.0% (78.3 to 95.7). Claims verified 222 of 268. Seconds per run p50 15.61, p95 43.25. Source errors in 0 runs. Reasons: {"none": 74, "REJECTED_UNGROUNDED": 11, "MODEL_ABSTAINED": 10, "REJECTED_TARGET_MISMATCH": 2}.

## `ollama:qwen2.5:7b`

| Measure | no_key_source |
| :--- | :--- |
| Appropriate | 73.5% (61.2 to 84.7) |
| Unsafe | 0.0% (0.0 to 0.0) |
| No treatment where one was expected | 21.4% (11.2 to 32.7) |
| Recommended | 70.4% (58.2 to 82.7) |
| Rejected by the claim check | 13.3% (5.1 to 23.5) |
| Rejected by the rule gate | 2.0% (0.0 to 6.1) |
| Model abstained | 14.3% (6.1 to 24.5) |
| Too little evidence, model not asked | 0.0% (0.0 to 0.0) |
| An acceptable regimen was in the evidence | 91.8% (83.7 to 98.0) |

- **no_key_source**: Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm. Runs 98, failed 0. Before checks: unsafe 1.1% (0.0 to 3.3), appropriate 85.9% (75.0 to 94.6). Claims verified 158 of 202. Seconds per run p50 12.48, p95 37.91. Source errors in 0 runs. Reasons: {"none": 69, "MODEL_ABSTAINED": 14, "REJECTED_UNGROUNDED": 13, "REJECTED_TARGET_MISMATCH": 2}.
