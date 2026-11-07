# Independent Benchmark: test split

- **Run (UTC)**: `2026-11-03T19:01:19.932394+00:00`
- **Cases**: 183 (43 resistance cases), split `test`, sha256 `0f0ba9e26a7c99c4`
- **Repeats per case**: 2
- **Local model temperature**: 0.7
- **Runs on the test split so far**: 1
- **Intervals**: 95% percentile bootstrap, resampling whole cases

> The answer key comes from curated evidence in moalmanac, not from anyone working on PERSEPHONE. It records whether a therapy has evidence behind it, not which option is best, what line of treatment applies, or every acceptable option, so a sound answer can score as not appropriate. No clinician has reviewed these cases.

## `ollama:llama3:8b`

| Measure | no_key_source | model_alone |
| :--- | :--- | :--- |
| Appropriate | 50.5% (43.2 to 57.7) | 23.5% (17.8 to 29.5) |
| Unsafe | 2.7% (0.5 to 5.5) | 0.3% (0.0 to 0.8) |
| No treatment where one was expected | 36.6% (29.8 to 43.4) | 75.7% (69.7 to 81.4) |
| Recommended | 44.0% (36.9 to 50.8) | 1.1% (0.3 to 2.2) |
| Rejected by the claim check | 11.7% (7.7 to 16.4) | 0.0% (0.0 to 0.0) |
| Rejected by the rule gate | 2.7% (0.8 to 5.2) | 98.4% (97.0 to 99.5) |
| Model abstained | 31.7% (25.4 to 38.3) | 0.0% (0.0 to 0.0) |
| Too little evidence, model not asked | 9.8% (6.0 to 14.8) | 0.0% (0.0 to 0.0) |
| An acceptable regimen was in the evidence | 77.0% (71.0 to 83.1) | 0.0% (0.0 to 0.0) |

- **no_key_source**: Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm. Runs 366, failed 0. Before checks: unsafe 16.5% (10.5 to 23.3), appropriate 63.9% (56.0 to 71.8). Claims verified 521 of 628. Seconds per run p50 8.03, p95 22.45. Source errors in 0 runs. Reasons: {"none": 161, "MODEL_ABSTAINED": 116, "REJECTED_UNGROUNDED": 43, "INSUFFICIENT_EVIDENCE": 36, "REJECTED_TARGET_MISMATCH": 10}.
- **model_alone**: The model with no retrieval, then the full gate with its approved citation lists. This is what existed before. Runs 366, failed 0. Before checks: unsafe 22.4% (16.7 to 28.4), appropriate 26.8% (21.0 to 33.1). Claims verified 0 of 0. Seconds per run p50 3.66, p95 4.61. Source errors in 0 runs. Reasons: {"REJECTED_UNVERIFIED_PMID": 233, "REJECTED_UNVERIFIED_TRIAL": 127, "none": 4, "NA (no contraindications or biomarker requirements to date.)": 1, "No contraindications or precautions mentioned in the evidence.": 1}.
