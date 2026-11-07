# Evidence pipeline, phase B: recovering lost answers

**Result: phase B did not clear its preregistered bar, so it is off by default.** It can be turned on with `PERSEPHONE_PHASE_B=1`.

## What phase B changes

Each change targets a cause found in saved runs on the MOAlmanac test, where an acceptable drug was in the evidence but the answer was lost.

| Cause on the MOAlmanac test | Change |
|---|---|
| The sufficiency check missed strong evidence filed under a broader disease name (oligodendroglioma under glioma, for example) | Glioma subtypes, myelodysplastic syndrome, liposarcoma, inflammatory myofibroblastic tumor and mastocytosis added to the disease table. Tumor-agnostic evidence counts for solid tumors. |
| Newer drugs were not recognised, so correct answers could never verify (tazemetostat and vorasidenib, 30 runs) | Name endings -metostat, -denib, -menib, -strant and some antibody-drug conjugates are recognised |
| Citations written as "EVIDENCE [ID]" were not found | The label is ignored when matching IDs |
| The model treated resistance to one drug as a reason to give no drug | The prompt says resistance applies to the drug named. After an abstention, the model is asked once more when curated evidence in its blocks supports a drug for this disease and alteration. |

On the saved MOAlmanac runs, which informed these changes, replay raised appropriate answers from 52% to 60%. Unsafe answers did not change, and one correct answer was lost. That replay is not a test.

## The test

The test is `research/preregistration/evidence_phase_b.md`, fixed and hashed before the run.

- **Cases:** 49 cases from the FDA list of companion diagnostics (`tests/independent_benchmark_v3`), run once.
- **Arms:** phase B on and phase B off, both with FDA labels turned off.
- **Model:** `llama3:8b` at temperature 0.7, with 2 repeats.

| Measure | Phase B on | Phase B off |
|---|---|---|
| Appropriate | 79.6% (68.4 to 90.8) | 76.5% (65.3 to 87.8) |
| Unsafe | 0.0% | 0.0% |
| No treatment where one was expected | 10.2% | 15.3% |
| Rejected by the claim check | 3.1% | 10.2% |

- **Main result:** phase B changed appropriate answers by **+3.1 points (95% interval −8.2 to +15.3)**, paired by case. The rule needed the interval above zero, so phase B is off by default.
- **Secondary result:** on the 9 cases unlike any earlier benchmark, phase B gained +44.4 points (+11.1 to +77.8). This is a small subgroup and doesn't change the rule.

## Why the gain was small here

Most FDA cases are well-known pairs, such as EGFR with osimertinib. The pipeline already handled those, because the earlier benchmarks shared their genes and cancers in 40 of the 49 cases. Phase B's fixes target rarer drugs and disease names. Showing whether they help reliably would need a larger test with more of those cases.

## Limits

- **Incomplete key:** the key lists only drugs with an FDA companion diagnostic.
- **Few resistance cases:** only 4 cases test resistance.
- **One model:** a single local model was tested.
- **No clinician review:** no clinician has reviewed the cases.
