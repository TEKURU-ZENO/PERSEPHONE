# PERSEPHONE Authoritative Product & Scientific Specification

**Document ID:** `SPEC-PERSEPHONE-MASTER-v2.0`  
**Status:** Active & Enforced in Code and CI  
**Governing Policy:** Real-World Evidence Only — Zero Synthetic Clinical Records

---

## 1. Intended Use & Scope

PERSEPHONE (*Predictive Evolutionary Reasoning System for Explainable Precision Healthcare & Oncology Network Engine*) is a reproducible, evidence-grounded, multimodal precision-oncology research and clinical-decision-support workstation.

### Intended Functions
1. **Multimodal Case Representation:** Ingest and harmonize real, de-identified clinical records (FHIR R4 / mCODE), somatic and germline genomics (raw and annotated VCF, CNVs, fusions, COSMIC v3.4 mutational signatures), radiology studies (DICOM CT/MR/PET with RECIST 1.1 lesion tracking), digital pathology (WSI / histopathology tissue compartments and cytopathology morphometry), and longitudinal laboratory/biomarker observations.
2. **Patient-Calibrated Longitudinal Modelling:** Estimate tumour kinetics and forecast uncertainty from real serial observations using mechanistic clonal models, statistical mixed-effects models, and bounded hybrid neural ODEs—explicitly refusing to extrapolate when measurements cannot identify model parameters.
3. **Outcome & Prognosis Intelligence:** Provide externally validated survival and response estimates with calibrated uncertainty intervals, population applicability checks, and automatic abstention outside validated cancer/treatment domains.
4. **Retrieval-First Evidence, Pharmacology & Trial Matching:** Synthesize verifiable claims from CIViC, MOAlmanac, FDA labels, DailyMed, PubMed, and ClinicalTrials.gov with deterministic resistance rules, KDIGO/CTCAE/CPIC safety checks, enzyme/label drug-interaction screening, and criterion-level trial eligibility evaluation.
5. **Authoritative OS Execution & Governance:** Execute every case through a single `ClinicalCaseContext`, a dependency-aware DAG scheduler, run-isolated cryptographic provenance (`RunScopedProvenanceLedger`), deterministic replay verification (`CaseReplayEngine`), and an immutable final `GovernanceDecisionRecord`.

### Explicit Non-Claims & Boundaries
- PERSEPHONE is **not** an autonomous prescribing device and does not replace an oncologist, pathologist, radiologist, or oncology pharmacist.
- Every clinical output requires review by an authorized clinician (`clinician_review_required = True`).
- Prospective clinical benefit is **not** established by retrospective benchmarks or in-silico simulations.
- Mechanistic simulations, reinforcement-learning schedules (`DQN`, `Actor-Critic`), and experimental perturbation models (`CellGemma`) reside in the **Scientific Sandbox** unless and until every preregistered external validation and integration gate passes.

---

## 2. Strict Four-Population Data Taxonomy

Scientific datasets and records are partitioned into four mutually exclusive population categories and **must never be pooled** into an undifferentiated category called "patients":

| Population Category | Code | Examples in PERSEPHONE | Permitted Scientific Role | Prohibited Misuse |
| :--- | :--- | :--- | :--- | :--- |
| **1. Human Clinical Cohorts** | `HUMAN_CLINICAL_COHORT` | Canadian IAS Prostate (`N=90`), Ghaffari Laleh NSCLC/Bladder (`N=1,472`, 5 trials), TCGA Pan-Cancer CDR (`N=11,160`), CPTAC-3, ICGC PCAWG | Clinical longitudinal forecasting, survival/ORR validation, human tissue/typing benchmarks | Never mixed with xenografts or cell lines |
| **2. Experimental Cancer Models** | `EXPERIMENTAL_CANCER_MODEL` | Novartis PDXE (`277` models, `4,705` curves), GDSC2 (`969` lines × `286` drugs), DepMap 24Q4, Tahoe-100M single-cell perturbations | Preclinical clonal dynamics, cell-line drug-sensitivity ranking, single-cell perturbation validation | Never reported as human clinical outcomes or patient IC50s |
| **3. Molecular & Genomic References** | `MOLECULAR_GENOMIC_REFERENCE` | COSMIC v3.4 SBS96, CIViC, MOAlmanac, CGI Biomarkers, OncoKB Cancer Gene List, ClinVar, CPIC, FDA SPL / DailyMed, MSigDB | Variant interpretation, signature deconvolution, curated drug-gene & safety rules | Never evaluated circularly as an "independent" test of a model that reads the same snapshot |
| **4. Radiology & Pathology Collections** | `RADIOLOGY_PATHOLOGY_COLLECTION` | Open-access DICOM CT/MR series, UCI WDBC FNA nuclear morphometry (`N=569`), Human Protein Atlas v25 IHC pathology | Lesion measurement, RECIST tracking, tissue compartment & cytopathology validation | Never substituted with synthetic pixel arrays in clinical benchmarks |

---

## 3. Measurement & Output Epistemic Classes

Every datum in `ClinicalCaseContext` and on the workstation UI carries one of five explicit epistemic classes:

1. `OBSERVED_CLINICAL_MEASUREMENT` — Direct measurement from a real human patient with timestamp, unit, and source record ID (e.g., serum PSA, eGFR, CT target lesion diameter, somatic VCF call).
2. `EXPERIMENTAL_MEASUREMENT` — Direct assay measurement from a preclinical model (e.g., GDSC2 cell-line $\ln(\text{IC}_{50})$, PDX tumour volume, Tahoe-100M single-cell expression).
3. `VERIFIED_REFERENCE_FACT` — Curated assertion from a versioned, hash-locked external knowledge base or regulatory label (e.g., FDA boxed warning, CPIC allele function, CIViC Tier A resistance record).
4. `MODEL_DERIVED_ESTIMATE` — Output of an externally validated statistical or machine-learning model applied within its supported domain, accompanied by model version, uncertainty interval, and external validation summary.
5. `SANDBOX_SIMULATION_HYPOTHESIS` — Output of an uncalibrated mechanistic simulation, counterfactual scenario, RL policy, or gated research model (`CellGemma`). Always carries a mandatory `simulation_notice` and **cannot** set or upgrade a clinical governance verdict.

---

## 4. Mandatory Record-Origin & Provenance Contract

Every record entering the scientific data plane must satisfy `RecordOriginContract` (`backend/python/compute/common/provenance_contract.py`):

| Field | Requirement |
| :--- | :--- |
| `record_origin` | One of `HUMAN_CLINICAL_COHORT`, `CLINICAL_TRIAL`, `EXPERIMENTAL_ASSAY`, `VERIFIED_REFERENCE`, `CLINICIAN_ENTERED_CASE` |
| `source_dataset` | Exact dataset, registry, or clinical source identifier |
| `source_record_id` | Original de-identified record ID or mapped case identifier |
| `source_version` | Dataset release, snapshot date, or schema version |
| `source_file_hash` | SHA-256 digest of the source file or canonical payload |
| `license_and_access` | License (e.g., `CC0-1.0`, `CC-BY-4.0`, `NCI-GDC-Open`) and permitted research use |
| `measurement_method` | Assay, sequencing platform, imaging modality, or clinical entry method |
| `collection_time` | ISO-8601 observation timestamp or clinical study day (`NOT_RECORDED` if absent in historical cohort) |
| `processing_history` | Ordered list of normalizations, filters, and annotations applied |
| `missingness_status` | Explicit map or status (`COMPLETE`, `PARTIAL_WITH_EXPLICIT_MISSING`, `MISSING`, `NOT_MEASURED`, `INVALID`) |
| `validation_status` | One of `SOURCE_VERIFIED`, `SCHEMA_VALIDATED`, `QUALITY_CONTROLLED`, `CLINICIAN_ENTERED_UNVERIFIED` |

### Prohibited Material
- Synthetic patient profiles, developer-invented clinical histories, or seeded demo patients (`patient-a`, `Elena Rostova`, `Marcus Vance`, etc.) are **banned** from active compute, training, calibration, benchmarks, and UI state.
- Missing laboratory values, variants, HRD/TMB scores, imaging, or treatment histories **must remain explicitly `None` / `NOT_MEASURED`**—never filled with default constants.
- Assumed ODE coefficients in `research/model_params.json` are restricted to `SANDBOX_SIMULATION_HYPOTHESIS` and rejected by patient-specific clinical prediction pathways.

---

## 5. Authoritative Governance Verdicts

The OS Governance Plane evaluates the complete case after all upstream planes finish and emits one immutable `GovernanceDecisionRecord` with `decision_status` in:
- `SUPPORTED` — Verified clinical evidence supports the candidate option, required safety labs and biomarkers are present and cleared, no unmitigated resistance or severe interaction exists, and no critical upstream plane failed.
- `CAUTION` — Evidence exists, but moderate organ impairment, label drug-drug interaction, pharmacogenomic dose adjustment, or weak entailment requires explicit clinician modification/sign-off.
- `ABSTAIN` — Safety contraindication, curated resistance mutation, unclear alteration type in a fusion-driver gene, or out-of-distribution refusal.
- `INSUFFICIENT_EVIDENCE` — Missing required clinical/lab inputs, unrecorded point mutation without curated support, or insufficient retrieved evidence.
- `SYSTEM_ERROR` — Critical plane failure, corrupted provenance chain, or invalid input unit/schema.
