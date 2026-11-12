# Model comparison: qwen2.5:7b against llama3:8b

Written on 2026-11-10, before qwen2.5:7b has seen any benchmark case. It was tried only on two developer cases, to check that it returns valid output.

## Question

With everything else the same, does qwen2.5:7b give more appropriate answers than llama3:8b, without more unsafe ones?

## Test sets

- **FDA set:** `tests/independent_benchmark_v3`, 49 cases. This is its second use. Its first, on 2026-11-07, tested phase B. Neither model, nor any setting compared here, was chosen using it.
- **Label set:** `tests/independent_benchmark_v4`, 21 cases from current US drug labels, none of which repeats a case in an earlier benchmark. This is its first use.

Each set is run once with `--final-test`, which adds a line to its ledger.

## Arms

`no_key_source`: FDA labels off, both sets keyed on FDA sources, phase B off (the default). Temperature 0.7, 2 repeats per case. The two models are the only difference.

## Main result

Appropriate answers, qwen2.5:7b minus llama3:8b, averaged per case over all 70 cases from both sets, with a 95% bootstrap interval that resamples whole cases (10,000 resamples, seed 42).

## Decision rule

qwen2.5:7b becomes the default local model if both hold:

- the interval's lower end is above 0;
- its unsafe rate is no higher than llama3:8b's.

Otherwise llama3:8b stays the default.

## Also reported

- Each set on its own.
- The 9 label cases with no gene and cancer in an earlier benchmark.
- Unsafe answers on the 6 resistance cases.
- No treatment where one was expected.
- Seconds per run.

## Limits known in advance

- **Small set:** 70 cases is still small.
- **Few resistance cases:** only 6 test resistance.
- **Second use:** the FDA set has been used once already.
- **Incomplete keys:** both keys list only drugs with FDA labelling, so a sound answer can score as not appropriate.
