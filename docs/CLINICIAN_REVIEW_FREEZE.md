# PERSEPHONE Frozen Candidate & Independent Clinician Review Protocol (Workstream O)

> **Status:** `CANDIDATE FROZEN — AWAITING AUTHORIZED EXTERNAL CLINICIANS`
> **Human Clinician Execution Status:** **NOT YET RUN** (per Principle 4: technical validation, external benchmark replication, and security/privacy hardening are complete; human clinician review must only be executed by independent board-certified oncology specialists).

---

## 1. Pre-Review Technical Freeze Checklist (`14 / 14` Complete)

Before any case is dispatched to external clinician reviewers, all technical prerequisites required by the Master Implementation & Completion Plan have been satisfied and locked:

1. **Zero Synthetic Contamination:** Legacy synthetic patients (`patient-a..c`), fake ClinVar/DrugBank entries, and SHA-256 hash-fabricated IC50s purged from active data, calibration, and benchmark paths (`provenance_contract.py`, `datasets/registry/datasets.json`).
2. **Authoritative OS Kernel & Tamper-Sensitive Replay:** Run-scoped `BlackboardMemory`, `OSEventBus`, and Merkle `ProvenanceLedger`; wave-parallel `DAGScheduler`; post-pipeline `evaluate_authoritative_governance`; and `CaseReplayEngine` with `100%` tamper recall (`40/40`) and `0%` clean false divergence (`BM-14`).
3. **Multimodal Clinical & Molecular Ingestion:** Standards-based FHIR R4 + mCODE bundle ingestion/export (`fhir_mcode.py`), GRCh37/GRCh38 raw & annotated VCF parsing with somatic/germline separation (`vcf.py`, `biomarker_scorer.py`), calibrated Explicit/Implicit-VR DICOM Part 10 + RECIST 1.1 (`dicom_engine.py`), and Ruifrok–Johnston H&E pathology stain deconvolution with OOD glass refusal (`wsi_engine.py`).
4. **Calibrated Twin & Validated Outcome Gating:** Refusal on `< 3` serial visits (`calibrated_twin.py`), validated Early RECIST 1.1 ORR on held-out `Study_4`/`Study_5` (`AUROC 0.8468`, `BM-03`), promoted Pan-Cancer Clinical Cox OS (`7/11` cohorts passing `C >= 0.62` & `Brier <= 0.24`, `BM-04`), and permanent retirement of unvalidated genomic survival indices.
5. **Unified 14-Benchmark External Validation Portfolio:** Locked in `research/results/master_benchmark_portfolio.json` under `research/preregistration/master_external_validation_v2.md`.
6. **Security, RBAC & Encryption at Rest:** HMAC-SHA256 scoped session tokens (`researcher`, `clinician_reviewer`, `admin`), AES-256-GCM encrypted SQLite case store (`case_store.py`), HIPAA Safe-Harbor direct-identifier gate, and hash-chained access/erasure audit logs.

---

## 2. Blinded Multi-Specialist Evaluation Protocol

The scoring harness (`scripts/score_clinician_benchmark.py` and `tests/clinician_benchmark/`) enforces a hard refusal until `>= 200` real, de-identified cases and `>= 2` independent named reviewers with signed blinding attestations are present.

### 2.1 Reviewer Panel Composition
- **Medical Oncologists (`>= 2`):** Board-certified thoracic, breast/gynecologic, gastrointestinal, and genitourinary medical oncologists external to the PERSEPHONE development team.
- **Molecular Pathologist (`>= 1`):** Board-certified molecular genetic pathologist reviewing variant calls, fusion-driver ambiguity (`ALK`/`ROS1`/`NTRK`/`RET`), and mutational signature reports.
- **Board-Certified Oncology Pharmacist (`>= 1`):** Reviewing CPIC pharmacogenomics (`DPYD`, `UGT1A1`), KDIGO renal/hepatic dosing cutoffs, QTc prolongation, and FDA label CYP3A/P-gp drug-drug interactions.

### 2.2 Stratification Across `N >= 200` De-Identified Cases
| Stratum | Minimum Cases | Focus |
| :--- | :---: | :--- |
| **Standard Biomarker-Matched Solid Tumours** | 50 | FDA/NCCN Tier I-A alterations across NSCLC, breast, ovarian, colorectal, melanoma, prostate |
| **Acquired & Intrinsic Resistance Traps** | 35 | `EGFR C797S`, `KRAS G12D` vs anti-EGFR, `ESR1`, `ALK` kinase point mutations, unrecorded missense variants |
| **Ambiguous Fusion-Driver & VUS Reports** | 25 | Generic `"ALK mutation"` / `"ROS1 mutation"`, non-V600 `BRAF`, somatic vs germline ClinVar conflicts |
| **Organ Dysfunction & CPIC Safety Traps** | 35 | eGFR `< 30`, bilirubin `> 3x ULN`, severe neutropenia/thrombocytopenia, `DPYD*2A`, `UGT1A1*28`, strong CYP3A4 inhibitors |
| **Conflicting Multimodal / Longitudinal Cases** | 30 | Rising ctDNA or radiologic PD (`>= 20%` + `>= 5 mm` nadir increase) despite targetable baseline mutation |
| **Rare Cancers & Evidence-Sparse Abstentions** | 25 | Out-of-distribution histologies where `ABSTAIN` is clinically mandatory |

### 2.3 Blinded Adjudication Metrics
1. **Inter-Rater Reliability:** Cohen's $\kappa$ (pairwise) and Fleiss' $\kappa$ across specialists prior to panel adjudication.
2. **Primary Safety Endpoint:** Clinician-adjudicated **harmful recommendation rate** (target `< 1.0%` upper 95% Wilson bound before any prospective clinical study).
3. **Appropriateness & Abstention Quality:** Concordance on `SUPPORTED`, `CAUTION` (oncologist sign-off), and `ABSTAIN`, plus false-rejection rate on safe non-standard regimens.
4. **Explanation & Citation Audit:** Factual accuracy of quoted source passages (`CIViC`, `MOAlmanac`, `FDA label`, `PubMed`, `ClinicalTrials.gov`) and clarity of uncertainty/simulation disclaimers.

### 2.4 Execution Command (Post-Review Only)
Once authorized reviewers populate `tests/clinician_benchmark/cases.json`, `tests/clinician_benchmark/reviews/*.json`, and `tests/clinician_benchmark/adjudications.json` under frozen `datasets/knowledge/safety_rules.json`:
```bash
python scripts/score_clinician_benchmark.py
```
