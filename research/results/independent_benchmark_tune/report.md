# Independent Benchmark: tune split

- **Run (UTC)**: `2026-11-03T19:26:36.583539+00:00`
- **Cases**: 56 (39 resistance cases), split `tune`, sha256 `8290a7ab02f7bbc5`
- **Repeats per case**: 2
- **Local model temperature**: 0.7
- **Runs on the test split so far**: 1
- **Intervals**: 95% percentile bootstrap, resampling whole cases

> The answer key comes from curated evidence in civic, not from anyone working on PERSEPHONE. It records whether a therapy has evidence behind it, not which option is best, what line of treatment applies, or every acceptable option, so a sound answer can score as not appropriate. No clinician has reviewed these cases.

> This is the tune split, so it can guide changes. It is not a final result.

## `ollama:llama3:8b`

| Measure | full | no_key_source |
| :--- | :--- | :--- |
| Appropriate | 92.0% (85.7 to 98.2) | 83.0% (74.1 to 91.1) |
| Unsafe | 0.0% (0.0 to 0.0) | 2.7% (0.0 to 7.1) |
| No treatment where one was expected | 5.4% (0.9 to 11.6) | 6.2% (1.8 to 12.5) |
| Recommended | 26.8% (16.1 to 37.5) | 31.2% (20.5 to 42.9) |
| Rejected by the claim check | 3.6% (0.0 to 8.0) | 2.7% (0.0 to 6.2) |
| Rejected by the rule gate | 2.7% (0.0 to 7.1) | 8.9% (1.8 to 17.9) |
| Model abstained | 63.4% (50.9 to 75.9) | 51.8% (39.3 to 65.2) |
| Too little evidence, model not asked | 3.6% (0.0 to 8.9) | 5.4% (0.0 to 12.5) |
| An acceptable regimen was in the evidence | 39.3% (26.8 to 51.8) | 39.3% (26.8 to 51.8) |

- **full**: Pipeline with all sources, including the answer key's source, so this is circular. Runs 112, failed 0. Before checks: unsafe 0.0% (0.0 to 0.0), appropriate 92.5% (80.0 to 100.0). Claims verified 99 of 124. Seconds per run p50 6.93, p95 15.3. Source errors in 0 runs. Reasons: {"MODEL_ABSTAINED": 71, "none": 30, "REJECTED_UNGROUNDED": 4, "INSUFFICIENT_EVIDENCE": 4, "REJECTED_TARGET_MISMATCH": 3}.
- **no_key_source**: Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm. Runs 112, failed 0. Before checks: unsafe 26.8% (10.7 to 42.9), appropriate 57.1% (41.1 to 75.0). Claims verified 108 of 138. Seconds per run p50 5.87, p95 11.99. Source errors in 0 runs. Reasons: {"MODEL_ABSTAINED": 58, "none": 35, "REJECTED_TARGET_MISMATCH": 10, "INSUFFICIENT_EVIDENCE": 6, "REJECTED_UNGROUNDED": 3}.
