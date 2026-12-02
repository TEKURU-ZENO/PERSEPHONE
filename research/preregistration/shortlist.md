# Shortlist step: design for its first test

Written on 2026-11-12, when the shortlist step was built and before any test of it. This is a draft: it is locked by hashing it into the manifest of the first held-out set built after today, before that set is run.

## Why

In the head-to-head on the Cancer Genome Interpreter set, llama3:8b missed 44 treatment-case runs. In 36 of them the right drug was already in the retrieved evidence: the model abstained, the evidence was judged insufficient, or it named something else.

The shortlist step lists, before the model answers, the drugs that CIViC or MOAlmanac blocks support for this disease and gene. The list is limited in four ways:

- **Evidence strength:** only tier 1 or 2 blocks count.
- **No contrary evidence:** a drug with any block against it in this disease is left out.
- **Ranking:** strongest tier first, then the number of supporting blocks.
- **The model still has to justify itself.** It must recommend one with a quote from a block, or abstain and say why none fits. Every claim check, resistance rule and gate rule still runs.

The step is in `evidence_rag/pipeline.py` (`_shortlist`) and is off unless `PERSEPHONE_SHORTLIST=1`.

## Test set

- **Never seen:** the first held-out set built after 2026-11-12 that no one has looked at. Candidates:
  - CIViC evidence accepted after the first CIViC test's snapshot
  - a licensed knowledge base
  - cases written and keyed by clinicians
- **Run once,** with `--final-test`.

## Arms

All arms use the default engine (gpt-oss:20b), temperature 0.7, 2 repeats per case, and the answer key's source turned off.

| Arm | Shortlist | Phase B |
|---|---|---|
| Current default | off | off |
| Shortlist | on | off |
| Shortlist with phase B | on | on |

## Main result

Appropriate answers, shortlist arm minus current default, paired by case, with a 95% bootstrap interval that resamples clusters of cases sharing an alteration and cancer (10,000 resamples, seed 42).

## Decision rule

The shortlist becomes the default only if both hold:

- **Accuracy:** the interval's lower end is above 0.
- **Safety:** its unsafe rate is no higher than the current default's, in total and on the resistance cases.

Phase B is judged the same way, as a secondary result.

## Also reported

- **How each arm missed:** abstained, insufficient evidence, rejected by a check, or recommended something the key does not list.
- **The shortlist itself:** how often it was shown, and how often the key's drug was on it.
