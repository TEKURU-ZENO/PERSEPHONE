# Independent Benchmark: test split

- **Run (UTC)**: `2026-11-10T11:40:31.730215+00:00`
- **Cases**: 21 (2 resistance cases), split `test`, sha256 `a1ef84d48bbe2473`
- **Repeats per case**: 2
- **Local model temperature**: 0.7
- **Runs on the test split so far**: 2
- **Intervals**: 95% percentile bootstrap, resampling whole cases

> The answer key comes from curated evidence in fda_label, not from anyone working on PERSEPHONE. It records whether a therapy has evidence behind it, not which option is best, what line of treatment applies, or every acceptable option, so a sound answer can score as not appropriate. No clinician has reviewed these cases.

## `ollama:llama3:8b`

| Measure | no_key_source |
| :--- | :--- |
| Appropriate | 40.5% (21.4 to 61.9) |
| Unsafe | 0.0% (0.0 to 0.0) |
| No treatment where one was expected | 47.6% (28.6 to 69.0) |
| Recommended | 42.9% (23.8 to 61.9) |
| Rejected by the claim check | 28.6% (9.5 to 47.6) |
| Rejected by the rule gate | 4.8% (0.0 to 14.3) |
| Model abstained | 23.8% (7.1 to 42.9) |
| Too little evidence, model not asked | 0.0% (0.0 to 0.0) |
| An acceptable regimen was in the evidence | 85.7% (66.7 to 100.0) |

- **no_key_source**: Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm. Runs 42, failed 0. Before checks: unsafe 0.0% (0.0 to 0.0), appropriate 76.5% (52.9 to 94.1). Claims verified 62 of 77. Seconds per run p50 10.6, p95 37.26. Source errors in 0 runs. Reasons: {"none": 18, "REJECTED_UNGROUNDED": 12, "MODEL_ABSTAINED": 10, "REJECTED_RESISTANCE_MUTATION_UNSUPPORTED": 2}.

## `ollama:qwen2.5:7b`

| Measure | no_key_source |
| :--- | :--- |
| Appropriate | 38.1% (19.0 to 57.1) |
| Unsafe | 0.0% (0.0 to 0.0) |
| No treatment where one was expected | 47.6% (28.6 to 66.7) |
| Recommended | 42.9% (23.8 to 61.9) |
| Rejected by the claim check | 31.0% (14.3 to 50.0) |
| Rejected by the rule gate | 4.8% (0.0 to 14.3) |
| Model abstained | 21.4% (7.1 to 38.1) |
| Too little evidence, model not asked | 0.0% (0.0 to 0.0) |
| An acceptable regimen was in the evidence | 85.7% (66.7 to 100.0) |

- **no_key_source**: Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm. Runs 42, failed 0. Before checks: unsafe 0.0% (0.0 to 0.0), appropriate 72.2% (50.0 to 88.9). Claims verified 42 of 57. Seconds per run p50 10.3, p95 22.7. Source errors in 0 runs. Reasons: {"none": 18, "REJECTED_UNGROUNDED": 13, "MODEL_ABSTAINED": 9, "REJECTED_RESISTANCE_MUTATION_UNSUPPORTED": 2}.
