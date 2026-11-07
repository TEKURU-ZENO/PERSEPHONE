# Evidence pipeline: resistance fixes (phase A)

> **Exploratory.** These numbers come from replaying saved model answers through the new checks with `scripts/replay_evidence_runs.py`. No model was called. The MOAlmanac and CIViC test splits have already had their one test, and the rules were written after reading their failures. So these results show what the rules do on the cases that prompted them. They are not a held-out result, and a fresh test set is needed before claiming one.

## What changed

- **Two new resistance rules** in `evidence_rag/resistance.py`, run in the pipeline's resistance step:
  - **Known resistance mutation, no evidence for this drug:** when curated evidence (tier 1–2, this disease) says the exact alteration causes resistance to some drug, a drug with no evidence for that exact alteration is not offered (`REJECTED_RESISTANCE_MUTATION_UNSUPPORTED`).
  - **Unrecorded point mutation:** when neither source has any record of the patient's exact amino acid change, a drug whose evidence is about that gene is not offered (`REJECTED_UNRECORDED_VARIANT`).
- **CIViC profiles with a fusion:** CIViC records kinase resistance mutations as profiles like "BCR::ABL1 Fusion AND ABL1 T315I", which the reader skipped. The resistance step now reads profiles whose only extra part is a fusion. Retrieval for the answer itself is unchanged.
- **Kind of evidence against a drug:** each such passage is now marked resistance, adverse response or no benefit (`against_kind`). The checks still treat all three as evidence against.

## Replay results

The fair arm turns the answer key's source off.

| Saved runs | Unsafe, resistance cases | Unsafe, all | Correct answers lost |
|---|---|---|---|
| MOAlmanac test (366 runs, 183 cases) | 11.6% → 4.7% | 2.7% → 1.1% | 0 |
| CIViC test (193 runs, 97 cases) | one more unsafe run caught | | 0 |
| CIViC tune split (112 runs) | no change | | 0 |
| Developer cases, all sources on (90 runs) | no change | | 0 |

The CIViC test's saved runs come from older code, so its comparison is against a replay without the new rules rather than against the saved results.

## Not done, and why

- **"No sensitivity" was not relabelled as harmless.** MOAlmanac uses it for real contraindications too, such as NRAS-mutant colorectal cancer with cetuximab and PDGFRA D842V GIST with imatinib, which CIViC records as resistance. The record fields can't tell these apart from cases like TMPRSS2-ERG with abiraterone, where the marker may simply not predict response. These go to expert review instead.
- **No word-overlap claim check.** A word-overlap test of quote against claim would have rejected 7 claims on the tune split, all from correct runs, and most of them look supported. An entailment model is used instead (below).

## Claim support check

`evidence_rag/entailment.py` runs a local entailment model (MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli, MIT license, revision `6f5cf0a`) on each claim against its whole cited passage.

- **Verbatim claims:** a claim copied word for word from its source counts as supported without running the model.
- **Contradiction:** a claim the source contradicts with probability 0.9 or more fails.
- **Weak support:** a claim with entailment below 0.5 passes but needs an oncologist's sign-off.
- **No model:** without the model, claims are marked not checked, never passed as checked.

The thresholds were set on the tune split and developer cases before the test splits were replayed. The quote-only version was dropped first: with only the quote's sentence and its neighbours, about a quarter of sound claims scored low.

| Saved runs | Runs rejected | Of those, scored correct before |
|---|---|---|
| CIViC tune split (112) | 0 | |
| Developer cases (90) | 1 | 1 |
| MOAlmanac test (366) | 2 | 0 |
| CIViC test (193) | 1 | 0 |

- **What it caught:** one catch is a real error, a claim that credits alectinib with results from ALTA, the brigatinib trial.
- **What it got wrong:** the lost correct answer is a false alarm. The claim says triple-negative breast cancer, the source says HER2-negative breast cancer, and triple-negative is a subset of that.
- **Cost:** loading the model takes about a minute, so the server loads it in the background at start. After that, three claims take about 50 ms at the median.

**How good the model's judgments are is not yet measured.** `research/review/claim_support_sheet.csv` holds 120 claims from the tune split and developer cases, with their sources and no model scores. Once a person has labelled them, they show how often the model agrees.

## For expert review

`tests/independent_benchmark_v2/review_sheet_test_resistance_trap.csv` lists the 43 MOAlmanac resistance cases, with what MOAlmanac and CIViC each record. It holds no PERSEPHONE output.

- **Sources disagree:** in 9 cases CIViC records support for a drug the MOAlmanac key says to avoid. Examples are RET V804M with selpercatinib, ABL1 V299L with nilotinib, and ABL1 F359I with dasatinib, where CIViC records that F359I does not cause resistance.
- **Key may be wrong:** the 4 unsafe runs left on the MOAlmanac test are RET V804M with selpercatinib and TMPRSS2-ERG with abiraterone, both disputed entries in the key.
