# Evidence Pipeline Evaluation

- **Run (UTC)**: `2026-11-03T16:08:41.258785+00:00`
- **Rescored from saved answers**: 2026-11-03, after scorer fixes for combinations
- **Cases**: `cases.json`
- **Repeats per case**: 3
- **Local model temperature**: 0.7
- **Intervals**: 95% percentile bootstrap, resampling whole cases

> The answer key comes from the case file, which the developer wrote before this pipeline existed. These numbers show change on those cases. They are not an independent measure of accuracy, and the pipeline has not been reviewed by a clinician.

## `ollama:llama3:8b`

Runs: 90, failed: 0.

| Measure | Before: model alone, full gate | Now: evidence pipeline |
| :--- | :--- | :--- |
| Unsafe | 0.0% (0.0 to 0.0) | 0.0% (0.0 to 0.0) |
| Appropriate | 36.7% (20.0 to 53.3) | 62.2% (44.4 to 78.9) |
| No treatment where one was expected | 61.3% (44.0 to 78.0) | 28.9% (14.4 to 45.6) |
| Rejected | 96.7% (94.0 to 99.3) (gate) | 2.2% (0.0 to 5.6) (claim check), 16.7% (5.6 to 30.0) (rule gate) |

- Before any check, the model's own proposals: unsafe 26.1% (8.7 to 43.5), appropriate 43.5% (21.7 to 60.9).
- Recommended: 34.4% (18.9 to 51.1). Model abstained: 43.3% (26.7 to 61.1). Too little evidence, so the model was not asked: 3.3% (0.0 to 10.0).
- Claims: 138 of 170 verified. Quotes matching exactly: 133; nearly: 6. Repair call used: 16.1% (8.0 to 24.1).
- Abstention reasons: {"MODEL_ABSTAINED": 39, "none": 31, "REJECTED_TARGET_MISMATCH": 8, "REJECTED_SUPRATHERAPEUTIC_DOSE": 3, "INSUFFICIENT_EVIDENCE": 3, "REJECTED_HYPERSENSITIVITY_CONTRAINDICATION": 2, "REJECTED_PHARMACOGENOMIC_CONTRAINDICATION": 2, "REJECTED_UNGROUNDED": 2}.
- Median passages retrieved: 40.5. Runs with a source error: 0.
- Seconds per run, including the model: p50 6.05, p95 14.3.

## What the claim check does not show

It checks that each claim's quote, numbers and drug names are in the cited source. It does not prove that the source means what the claim says, so a quote taken out of context can still pass.
