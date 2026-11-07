# Evidence pipeline, phase B: design fixed before the test

Written on 2026-11-07, before any phase B change and before the pipeline has seen `tests/independent_benchmark_v3`.

## Question

Do the phase B changes, which aim to keep correct answers the pipeline already found, raise the share of appropriate answers without raising unsafe ones?

## Test set

- **Source:** `tests/independent_benchmark_v3`, 49 cases built by `scripts/build_fda_cdx_benchmark.py` from the FDA list of authorized companion diagnostics (content current as of 2026-11-03).
- **Cases:** 45 treatment cases and 4 resistance cases.
- **Overlap:** 40 cases share a gene and cancer with an earlier benchmark. The other 9 are reported separately.
- **Runs:** the set is run once, with `--final-test`. That one run holds both arms.

## Arms

Both arms run without FDA labels, the answer key's source, on `ollama:llama3:8b` at temperature 0.7, with 2 repeats per case.

- `no_key_source`: the pipeline with phase B.
- `phase_a`: the same pipeline with phase B turned off (`PERSEPHONE_PHASE_B=0`). Phase A's resistance rules and claim support check stay on in both arms.

## Main result

The difference in appropriate answers, `no_key_source` minus `phase_a`, over all cases, with a 95% bootstrap interval that resamples whole cases.

## Decision rule

Phase B is kept if both hold:

- the interval's lower end is above 0;
- unsafe answers are no more frequent than in `phase_a`.

Otherwise phase B is turned off by default and the result is reported as it is.

## Also reported

- Unsafe answers.
- Answers with no treatment where one was expected.
- Results on the 9 cases not seen before.
- Each reason the pipeline gave for not answering.

## Limits known in advance

- **Incomplete key:** the key lists only drugs with an FDA companion diagnostic, so a sound answer can score as not appropriate.
- **Few resistance cases:** 4 is too few to judge safety.
- **Shared literature:** CIViC and MOAlmanac stay on, and they cover many of the same approvals.
- **One model:** only a single local model is tested.
