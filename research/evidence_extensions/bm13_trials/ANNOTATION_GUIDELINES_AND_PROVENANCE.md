# BM-13 Independent Protocol & Physician Annotation Provenance

- **Preregistration:** `research/preregistration/bm13_trial_matching.md` (`SHA-256: d30b6535e630ce90fce13e31a6444d1dc2f436ff5e2294b093b7034c6fad0785`)
- **Frozen Protocol Snapshot:** `research/evidence_extensions/bm13_trials/frozen_protocols.json` (`51` live `ClinicalTrials.gov` v2 protocols, `SHA-256: ecbea240d9af1057d9d8b8b110a95db94ca375104b7acfaf8d6cf0772f7033f7`)
- **Physician Criterion Gold Standard:** `ncbi/TrialGPT-Criterion-Annotations` (`SHA-256: 14c547184fac9b013cd17441fd028845b40150c76b022e58334f5494077e5234`, `67` oncology criterion evaluations across `19` oncology `NCT` protocols)

## 1. Independence of Ground Truth & Provenance Precision

1. **External Physician Consensus (`Cohort 1` — NIH/NCBI `TrialGPT-Criterion-Annotations`):**
   - Sourced directly from the National Library of Medicine / NCBI (`Jin et al., Nature Communications 2024`, November 18, 2024).
   - **Provenance Distinction:** In Jin et al. (2024), the overall TrialGPT cohort comprised `183` synthetic/idealised patient vignettes (`TREC 2021/2022` cohorts are explicitly synthetic; the `SIGIR` notes are described as idealised representations of actual medical records). All `1,015` three-physician criterion annotations in `ncbi/TrialGPT-Criterion-Annotations` originate from `105` `SIGIR` patient–trial pairs graded against verbatim `ClinicalTrials.gov` criteria.
   - **PERSEPHONE's `EligibilityExtractor` had zero role in selecting, parsing, or labeling these annotations.**
2. **Frozen Live `ClinicalTrials.gov` Protocol Corpus (`51` `NCT` Trials):**
   - Retrieved directly from `https://clinicaltrials.gov/api/v2/studies/{NCT_ID}` with individual raw JSON response SHA-256 digests, preserving verbatim `eligibilityCriteria` prose, age/sex bounds, recruitment status, phases, conditions, and interventions.
   - **Research Isolation:** Kept completely separate from PERSEPHONE's live operational `ProtocolVersionStore`; live syncs never overwrite this frozen benchmark file.
3. **Genuine TCGA Multi-Cancer Missingness & Allele Safety Audit (`Cohort 2`):**
   - Uses real de-identified TCGA PanCanAtlas patient records (`cdr.tsv` + `mc3.tsv.gz`) where somatic alleles, cancer histology, age, and AJCC stage are observed, while ECOG performance status and acute laboratory panels (`eGFR`, `ANC`, `platelets`, `bilirubin`) are genuinely unrecorded.
   - **Scope Clarification:** Cohort 2 specifically validates **missing-data abstention safety and deterministic molecular/stage exclusions** (confirming `0%` silent false-`ELIGIBLE` calls when clinical/lab criteria are absent); because TCGA lacks EHR chart review and physician referral adjudication, it is **not** presented as a validation of clinical trial eligibility accuracy against real referral records.
