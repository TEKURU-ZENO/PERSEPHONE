# PERSEPHONE Master Implementation Roadmap & 15-Point Acceptance Contract

This document records the engineering and scientific status of PERSEPHONE under the **Master Implementation & Completion Plan (v2.0)**. Rather than marking subsystems "complete" by UI presence alone, every workstream is tracked against real-data provenance, locked external benchmarks (`research/results/master_benchmark_portfolio.json`), and explicit epistemic boundaries (`docs/PRODUCT_SPECIFICATION.md`).

---

## 1. Non-Negotiable Scientific Principles

1. **Real-World Evidence Only:** Zero synthetic patient records, fabricated clinical outcomes, or hash-invented measurements in active datasets, calibration, or benchmarks (`RecordOriginContract` in `backend/python/compute/common/provenance_contract.py`).
2. **Independent Locked Benchmarks:** Every promoted capability is backed by a SHA-256-locked dataset, preregistered split, external/statistical baselines, and reproducible results (`BM-01` through `BM-14`).
3. **Scientific Honesty:** Negative and null external findings are preserved (`BM-01` inter-center PSA transfer, `BM-02` solid-tumour CT RECIST LVCF parity, ICGC transcriptomic survival retirement, CellGemma bulk RNA-seq gate rejection).
4. **Clinician Review Last:** Technical, external validation, and security/privacy gates are complete and frozen; live human clinician scoring (`docs/CLINICIAN_REVIEW_FREEZE.md`) awaits external board-certified specialists.

---

## 2. Workstream Status Matrix (Workstreams A – O)

| Workstream | Scope | Status | Epistemic Class & External Benchmark Evidence |
| :---: | :--- | :---: | :--- |
| **A** | **Product Specification & Population Separation** | ✅ Verified | `docs/PRODUCT_SPECIFICATION.md`; 4 non-pooled population classes (`HUMAN_CLINICAL_COHORT`, `EXPERIMENTAL_CANCER_MODEL`, `MOLECULAR_GENOMIC_REFERENCE`, `RADIOLOGY_PATHOLOGY_COLLECTION`). |
| **B** | **Synthetic Purge & Provenance Enforcement** | ✅ Verified | 11-field `RecordOriginContract`; verified TCGA-OV (`N=584`) + GDSC2/DepMap (`12` lines, `228` IC50s) extracts; `require_calibrated_patient_params()` blocks uncalibrated predictions. |
| **C** | **PERSEPHONE OS Kernel, DAG & Replay** | ✅ Verified | Run-scoped Blackboard/EventBus/Merkle Ledger, wave-parallel `DAGScheduler`, post-pipeline `evaluate_authoritative_governance`, `100%` replay tamper sensitivity (`BM-14`). |
| **D** | **Unified 14-Benchmark Registry** | ✅ Verified | `BenchmarkRegistry` (`BM-01`..`BM-14`): `10` superiority, `1` non-inferiority, `2` retained baselines, `1` gated experimental. |
| **E** | **Longitudinal Calibrated Digital Twin** | ✅ Verified | Refuses `< 3` visits; stacked PSA forecasting (`next_cycle.md`: `-0.45` RMSE on Cycle 3; `BM-01` inter-center parity); `LVCF` retained on CT diameters (`BM-02`); preclinical PDX (`BM-05`: `84/99` beat LVCF). |
| **F** | **Validated Clinical Outcome Modelling** | ✅ Verified | Visit-2 RECIST 1.1 Early ORR (`BM-03`: external `Study_4` AUROC `0.8468` vs `0.5205` baseline); Pan-Cancer Age+Stage Penalised Cox (`BM-04`: `7/11` cohorts promoted); transcriptomic risk retired. |
| **G** | **Genomics, Signatures & Pharmacogenomics** | ✅ Verified | Raw/annotated VCF (GRCh37/38, CNVs/fusions, CCF clonality), somatic vs germline separation (`BM-06`: `90%` vs `65%` gene-only), COSMIC v3.4 NNLS (`BM-07`), empirical GDSC2 IC50s (`BM-08`). |
| **H** | **CellGemma & Experimental Cell Perturbation** | ✅ Verified | 6-gate validator (`cell_response/gates.py`, `BM-09`): bulk RNA-seq rejected (`r=0.367 < 0.405`), Tahoe-100M exposure audited, quarantined from clinical twin. |
| **I** | **Evidence Intelligence & Safety Gate** | ✅ Verified | Retrieval-first DAG + DeBERTa entailment + FDA/DailyMed interaction check + unclear-fusion rule; CGI v5 (`2.0%` vs `39.2%` unsafe) + fresh non-overlapping v6 (`BM-12`: `0.0%` vs `20.0%` unsafe). |
| **J** | **Clinical Trial Matching & Live Connector** | ✅ Verified | `BM-13` out-of-patient validation across `1,015` three-physician annotations (`0.0%` false-eligible on ineligible, `0/1,152` on incomplete TCGA) + isolated ClinicalTrials.gov REST API v2 live sync, full all-criteria `STAIR`+hybrid retriever (`Recall@10=0.8923`, `NDCG@10=0.9346`), and tri-state `EligibilitySafetyGate`. |
| **K** | **Radiology DICOM & RECIST 1.1** | ✅ Verified | Pure-Python Explicit/Implicit-VR DICOM Part 10 parser, HIPAA PHI gate, sub-millimeter Feret calibration, longitudinal RECIST 1.1 preventing `73` false PD calls on `1,470` CT series (`BM-10`). |
| **L** | **Digital Pathology & Cytopathology** | ✅ Verified | Ruifrok–Johnston H&E optical density + `vinid/plip` fusion with `BM-11` external validation across 6 unseen hospitals (`AUROC 0.9777` vs `0.9616` hospital mean) + `CRC-VAL-HE-7K`; external dense segmentation retains `DenseNet121` (`0.6759` vs `0.6541` Dice). |
| **M** | **Clinical Data Interoperability (FHIR/mCODE)** | ✅ Verified | Standards-based FHIR R4 + mCODE bundle ingestion and `DiagnosticReport` provenance export (`fhir_mcode.py`). |
| **N** | **Local Research Security Prototype (RBAC & Encrypted Store)** | ✅ Prototype Verified | HMAC-SHA256 case-scoped bearer tokens (enforced across SCR + Node gateway), AES-256-GCM SQLite `EncryptedCaseStore`, recursive Safe-Harbor PHI rejection + FHIR stripping, no browser `localStorage` persistence, and SHA-256 hash-chained audit logs (not clinical/HIPAA certified; see [`SECURITY.md`](../SECURITY.md)). |
| **MOSAIC** | **Multimodal State, Adaptive Intervention & Causal Intelligence** | ✅ Verified | Strict 8-stage `PatientStateGraph` / `BiologicalEvidenceGraph` / `MosaicExecutionDAG`, fail-closed `CaseReplayEngine`, Bayesian twin (`PatientSpecificCalibrated ==> Identifiable`, split-conformal, `LVCF` retained), `OAK` `AIPW` (`ATE=-0.04643`, `N=700`), 44 immune concepts, `OAK` early-kinetics ablation (`N=674`, `AUROC 0.8597` vs Specialist `0.8600`), `Zo1SingleCellOperator` + `Frozen-Dev-Router-2Way` + `google/cellgemma-e4b` (`POTENTIALLY_TRAINING_EXPOSED`) on `Tahoe-100M` (`EXPERIMENTAL_CANCER_MODEL`). |
| **O** | **Independent Multi-Specialist Clinician Review** | ⏸️ Frozen / Ready | Technical freeze complete (`docs/CLINICIAN_REVIEW_FREEZE.md`, `tests/clinician_benchmark/`); awaiting external board-certified clinicians (`N >= 200` cases). |

---

## 3. 15-Item Master Completion Contract Checklist

- [x] **1. Zero synthetic contamination** in active research/clinical datasets, calibration, and benchmarks
- [x] **2. Dataset provenance & SHA-256 registry** across all 4 population categories
- [x] **3. Calibrated vs sandbox parameter separation** (`require_calibrated_patient_params`)
- [x] **4. Run-scoped PERSEPHONE OS kernel**, wave-parallel DAG scheduler, and tamper-sensitive `CaseReplayEngine`
- [x] **5. Unified 14-benchmark `BenchmarkRegistry`** with preregistered SHA-256 locks and baseline comparisons
- [x] **6. Standards-based FHIR R4 / mCODE clinical ingestion** and explicit missingness reporting
- [x] **7. Build-checked VCF genomic pipeline**, somatic/germline separation, and COSMIC v3.4 bootstrap CIs
- [x] **8. Empirical GDSC2 pharmacogenomics** and 6-gate CellGemma quarantine
- [x] **9. Calibrated longitudinal twin** (`>= 3` visits) with honest baseline retention (`LVCF` on CT diameters)
- [x] **10. Externally validated outcome models** (`BM-03` Early ORR, `BM-04` Clinical Cox OS) with domain-shift abstention
- [x] **11. DICOM Part 10 + RECIST 1.1 radiology** and Ruifrok–Johnston H&E pathology with OOD refusal gates
- [x] **12. Fresh non-overlapping v6 clinical safety benchmark** and criterion-level trial eligibility engine
- [x] **13. HMAC-SHA256 RBAC, AES-256-GCM encrypted case store**, and HIPAA Safe-Harbor de-identification
- [x] **14. Honest Workstation UI** (`957/957` escaped HTML interpolations, zero fabricated fallbacks)
- [ ] **15. Live Human Independent Clinician Review (`N >= 200`)** — *Frozen & packaged in [`CLINICIAN_REVIEW_FREEZE.md`](./CLINICIAN_REVIEW_FREEZE.md); requires external clinicians.*
