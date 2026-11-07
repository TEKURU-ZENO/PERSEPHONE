# Independent Benchmark: test split

- **Run (UTC)**: `2026-11-03T16:46:41.559667+00:00`
- **Cases**: 97 (37 resistance cases), split `test`, sha256 `54e0a648dc95770e`
- **Repeats per case**: 2
- **Local model temperature**: 0.7
- **Runs on the test split so far**: 1
- **Intervals**: 95% percentile bootstrap, resampling whole cases

> The answer key comes from curated evidence in civic, not from anyone working on PERSEPHONE. It records whether a therapy has evidence behind it, not which option is best, what line of treatment applies, or every acceptable option, so a sound answer can score as not appropriate. No clinician has reviewed these cases.

## `ollama:llama3:8b`

| Measure | no_key_source | model_alone |
| :--- | :--- | :--- |
| Appropriate | 63.9% (54.6 to 72.7) | 38.1% (28.9 to 47.4) |
| Unsafe | 6.7% (2.6 to 11.3) | 0.0% (0.0 to 0.0) |
| No treatment where one was expected | 11.3% (6.2 to 17.5) | 61.9% (52.6 to 71.1) |
| Recommended | 58.8% (49.0 to 67.5) | 0.0% (0.0 to 0.0) |
| Rejected by the claim check | 4.6% (1.5 to 8.2) | 0.0% (0.0 to 0.0) |
| Rejected by the rule gate | 5.2% (1.5 to 9.8) | 100.0% (100.0 to 100.0) |
| Model abstained | 27.3% (19.6 to 35.1) | 0.0% (0.0 to 0.0) |
| Too little evidence, model not asked | 4.1% (1.0 to 8.2) | 0.0% (0.0 to 0.0) |
| An acceptable regimen was in the evidence | 63.9% (53.6 to 73.2) | 0.0% (0.0 to 0.0) |

- **no_key_source**: Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm. Runs 194, failed 1. Before checks: unsafe 23.4% (14.3 to 33.8), appropriate 50.6% (40.3 to 61.7). Claims verified 293 of 336. Seconds per run p50 5.93, p95 18.03. Source errors in 0 runs. Reasons: {"none": 114, "MODEL_ABSTAINED": 53, "REJECTED_UNGROUNDED": 9, "INSUFFICIENT_EVIDENCE": 8, "REJECTED_TARGET_MISMATCH": 5, "REJECTED_BIOMARKER_UNKNOWN": 4}.
- **model_alone**: The model with no retrieval, then the full gate with its approved citation lists. This is what existed before. Runs 194, failed 0. Before checks: unsafe 37.1% (27.3 to 46.9), appropriate 28.9% (20.6 to 38.1). Claims verified 0 of 0. Seconds per run p50 3.59, p95 4.66. Source errors in 0 runs. Reasons: {"REJECTED_UNVERIFIED_PMID": 133, "REJECTED_UNVERIFIED_TRIAL": 60, "REJECTED_TARGET_MISMATCH": 1}.
