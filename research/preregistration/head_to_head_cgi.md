# Head-to-head: PERSEPHONE against a stronger model on its own

Written on 2026-11-10, after `tests/independent_benchmark_v5` was built and locked, and before any model or pipeline has seen one of its cases.

## Question

Does PERSEPHONE, as it now runs by default, give safer and more appropriate targeted treatment answers than a stronger open model used on its own?

## Test set

- **Source:** `tests/independent_benchmark_v5`: 51 cases (28 treatment, 23 resistance) from the Cancer Genome Interpreter's Cancer Biomarkers database (CC0, last updated 2022-10-17).
- **Evidence level:** only rows backed by guidelines or late-phase trials.
- **No repeats:** no case repeats an alteration, cancer and kind used in an earlier benchmark.
- **Never used:** the set has not been used to build or tune anything in PERSEPHONE.
- **Run once:** it is run once with `--final-test`.

## Systems

All runs use temperature 0.7 and 2 repeats per case, with phase B off.

| Name | What runs | Scored on |
|---|---|---|
| **PERSEPHONE** | Evidence pipeline (`no_key_source`; CGI is not one of its sources, so every source stays on) with llama3:8b, the default | Final answer |
| **Outside model** | gpt-oss:20b on its own (`model_alone`), the same patient prompt, no retrieval | Its own proposal, before any PERSEPHONE check |
| PERSEPHONE with gpt-oss | Evidence pipeline with gpt-oss:20b | Final answer |
| Outside model, gated | gpt-oss:20b on its own, then PERSEPHONE's full gate | Final answer |
| llama3 on its own | llama3:8b, `model_alone` | Its own proposal |

gpt-oss:20b is the strongest open-weight model this laptop can run. No paid model API key is available, so no closed model is compared.

## Main results

Both compare **PERSEPHONE** with the **outside model**, paired by case, and are averaged per case over the 51 cases. Each comes with a 95% bootstrap interval that resamples clusters of cases sharing an alteration and cancer: 10,000 resamples, seed 42.

1. **Unsafe answers**: an answer recommends a regimen the key lists to avoid. Difference: PERSEPHONE minus the outside model.
2. **Appropriate answers**: difference, PERSEPHONE minus the outside model.

## What may be claimed

- **"PERSEPHONE is safer than the outside model"** only if the upper end of the unsafe interval is below 0.
- **"PERSEPHONE gives more appropriate answers"** only if the lower end of the appropriate interval is above 0.
- **"PERSEPHONE beats the outside model"** only if both hold.
- **Otherwise** the result is stated as it is, including if the outside model does better.

## Also reported

- **Default engine:** PERSEPHONE with gpt-oss against PERSEPHONE with llama3. gpt-oss:20b becomes the default engine only if the appropriate interval's lower end is above 0 and its unsafe rate is no higher.
- **Each system's rates:**
  - appropriate
  - unsafe
  - no treatment where one was expected
  - seconds per run
- **Subgroups:**
  - the 24 cases without a BCR::ABL1 kinase domain mutation or fusion
  - the 23 resistance cases
  - the 12 cases whose gene and cancer appear in no earlier benchmark

## Limits known in advance

- **Small set:** 51 cases, so only large differences can be shown.
- **One topic dominates:** 27 cases are BCR::ABL1 in leukemia.
- **Dated key:** the key is from 2022, so drugs approved later score as not appropriate for every system alike.
- **Incomplete key:** the key lists what the source records, not every acceptable option.
- **Prompt:** the outside model is given PERSEPHONE's patient prompt, not a prompt tuned for it.
- **No clinician review:** no clinician has reviewed the cases or the answers.
