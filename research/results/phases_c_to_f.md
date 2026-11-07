# Phases C to F: changes and what they rest on

Written 2026-11-07. Each change is listed with the measurement behind it. Items that need data or people the project does not have are listed as not done.

## C. Cancer typing on STAR input

Measured by `scripts/measure_typer_gate.py`, results in `typer_gate_metrics.json`. The measurement uses 2,809 tumors from GDC cohorts outside TCGA (CPTAC-2, CPTAC-3, BeatAML, CGCI and APOLLO). The final model was fitted on TCGA alone, so these cohorts come from other pipelines as far as it is concerned. None of them is in the model's test.

- **Familiarity check (new).**
  - The limit is the 99th percentile of the model's reconstruction residual on its TCGA training tumors.
  - On the outside tumors, 2.5% were above it. The model's top choice was wrong for 34.8% of those, against 9.2% below it.
  - A STAR sample above the limit now gets no result, as the RSEM path already did for unfamiliar samples.
- **Type gate, now measured.**
  - The 5% gate wrongly refused 3.5% of outside tumors overall.
  - It refused 31% of head and neck tumors (HNSC), so cancers where it refuses more than 10% now carry a warning in the app.
- **Colon and rectal cancer scored together.** The gate adds the COAD and READ probabilities, in both the RSEM and STAR paths, because the model cannot tell them apart.
- **Not done: the CESC sink.** Fixing why out-of-pipeline tumors collapse into cervical cancer needs a model retrained across pipelines and new test cohorts. Until then, the familiarity check and the warnings are the guard.

## D. Tumor vs normal tissue

- **Metastatic breast cancer: no tissue call.** In its outside test, the newer model called 39.7% of metastatic breast tumors (CMI-MBC) normal tissue. A breast sample marked metastatic, or with stage 4 given, now gets no tissue call, and the app shows that rate.
- **Not done:**
  - Uterine thresholds would need new normal samples to refit without reusing the test.
  - The 8 cancers with no outside test need cohorts with real normal tissue.

## E. Outcomes

No change. The survival signatures added nothing on fresh donors, so genomic risk stays retired. Relapse prediction needs more intermittent hormone therapy PSA cohorts. Neither can move without new data.

## F. Platform

- **The governance rule score no longer decides on its own.** No outcome data exists to calibrate it.
  - A low score (below 0.55) used to force an abstention; it now asks for clinician review.
  - Explicit rules still abstain: contraindications, missing labs and conflicting signals.
- **No claimed endorsement.**
  - The abstention policy said it came from a "PERSEPHONE Clinical AI Governance Board / ESMO Precision Medicine Framework". It now says the thresholds are set by the developer and endorsed by no clinical body.
  - Approved results no longer say "verified and cleared under Clinical AI Governance Board standards". They say no rule stopped the result and that the oncologist decides.
- **Guideline references labelled.** The research intelligence guideline rules carried version numbers and dates that could not be traced.
  - The ASCO rule cited "2025 Update, 2025-06-10" for a guideline Crossref shows was published on 2020-10-20 (doi:10.1200/JCO.20.01924). It now shows the checked citation.
  - The ESMO and NCCN version, date, section, category and recommendation IDs could not be checked. Each reference now carries `verified: false` and says so.
- **Not done: agents.** Agent outputs are shown beside the decision but do not change it. That is deliberate, so that no unmeasured score can override a safety rule.

## Needs people, not code

- Expert review of the 43 MOAlmanac resistance cases (`tests/independent_benchmark_v2/review_sheet_test_resistance_trap.csv`).
- Labels for the 120 claims in `research/review/claim_support_sheet.csv`.
- The clinician benchmark in `tests/clinician_benchmark/`.
- Whether the "Sarah Lin" review in `tests/ai_eval/clinical_review.json` really happened.
- A check of the ESMO and NCCN guideline references against the guidelines themselves.
