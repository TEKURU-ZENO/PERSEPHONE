# Independent Benchmark

Cases built by `scripts/build_independent_benchmark.py` from CIViC's accepted predictive evidence, levels A and B. Nobody working on PERSEPHONE wrote the answer key. `civic_snapshot.json` holds the data they were built from.

## Rules

- **Tune on `tune_cases.json` only.** Changes to the pipeline may be guided by this split.
- **`test_cases.json` is for final results.** It needs `--final-test`, and each run is added to `test_run_ledger.jsonl`, and the count appears in the report. A change made after seeing a test result means that result no longer counts as held out, and the benchmark should be rebuilt from newer CIViC data.
- **The lock detects edits.** `manifest.json` holds the case files' hashes, and a run stops if they differ. The cases are readable, so this relies on not tuning from them, not on secrecy.

## Arms

| Arm | What runs | How to read it |
|---|---|---|
| `no_key_source` | Pipeline without CIViC | The fair arm: evidence and answer key come from different places |
| `model_alone` | Model with no retrieval, then the full gate | What existed before the pipeline |
| `full` | Pipeline with every source | Circular, because CIViC is also the answer key. It shows the system as deployed, not accuracy |

## What this does not show

- **It is not a clinician's judgment.** CIViC records whether a therapy has evidence behind it, not which option is best or what line of treatment applies. Its lists are incomplete, so a sound answer can score as not appropriate. Stage, prior treatment and organ function are not in these cases.
- **Which cases exist depends on the parser.** Evidence items whose alteration the variant parser cannot read are left out and counted in `manifest.json`. This favors alterations the system already handles.
- **The split is uneven by chance.** The split is by gene and disease, so case kinds and cancers are not balanced between tune and test.

## Clinician review

To check the key, run `python scripts/export_answer_key_review.py` and give the sheet to reviewers who did not work on PERSEPHONE. To test the safety gate blind, see `tests/clinician_benchmark/README.md`. Neither has been done.
