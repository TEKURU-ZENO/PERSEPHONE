# PERSEPHONE: Research Vision Against the Code (v2.0 Master Audit)

Updated 2026-12-04 after completion of the **PERSEPHONE Master Implementation & Completion Plan (Workstreams A–N + Frozen O)**. Sets the founding architecture against what is implemented, externally benchmarked, and enforced in code today.

## Status Key

| Status | Meaning |
|---|---|
| **Validated & Promoted** | Externally or out-of-sample benchmarked against baselines under a locked protocol (`PROMOTED` in `BenchmarkRegistry`) |
| **Baseline Retained** | Tested on held-out clinical data; complex model did not beat simple baseline, so the honest baseline is deployed (`RETAINED_BASELINE`) |
| **Gated Experimental** | Preclinical/experimental model implemented with strict quarantine gates (`GATED_EXPERIMENTAL` / `EXPERIMENTAL_CANCER_MODEL`) |
| **Sandbox Simulation** | Mathematical scenario exploration under explicit assumptions (`SANDBOX_SIMULATION_HYPOTHESIS`); never presented as clinical prediction |
| **Awaiting External Clinicians** | Technical implementation complete and frozen; awaits human specialist review (`Workstream O`) |

## Seven Core Objectives

| # | Objective | Status | Measured Evidence & Boundaries |
|---|---|---|---|
| 1 | **Precision oncology intelligence** | **Validated & Promoted** (safety & shortlist) | CGI v5 head-to-head: `2.0%` unsafe vs `39.2%` for `gpt-oss:20b` alone (`head_to_head_cgi.md`). Fresh non-overlapping CGI/CPIC v6 (`BM-12`, `N=40`): `0.0%` unsafe vs `20.0%` ungated keyword baseline (`97.5%` appropriate). End-to-end LLM selection outside `BCR::ABL1` remains an open research area. |
| 2 | **Temporal cancer evolution** | **Validated (PSA Cycle 3 & PDX) / Baseline Retained (CT)** | Stacked Hybrid + Single-Exponential beat Single-Exponential on held-out IAS Cycle 3 (`-0.45` log-PSA RMSE, `next_cycle.md`), while inter-center Winnipeg transfer showed parity (`BM-01`). On solid-tumour CT diameters (`BM-02`, `N=361` OAK), `LVCF` beat parametric/ODE forecasts (`mean rel MAE 0.1222`) and is retained. On 99 held-out PDX models (`BM-05`), Hybrid+LV beat `LVCF` on `84/99` (`EXPERIMENTAL_CANCER_MODEL`). |
| 3 | **Explainable medical AI** | **Validated & Promoted** (provenance & quote verification) | Every evidence claim requires verbatim source quotes + DeBERTa entailment check + run-scoped SHA-256 Merkle lineage (`BM-14`). Regimen scenarios use exact Mantel–Haenszel log-rank statistics and carry `SANDBOX_SIMULATION_HYPOTHESIS` labels. |
| 4 | **Multi-agent orchestration** | **Validated & Promoted** (kernel & DAG) | `PersephoneKernel` runs wave-parallel Kahn topological scheduling (`DAGScheduler`) with `RunScopedBlackboard`, `RunScopedEventBus`, `BLOCKED_MISSING_DEPENDENCY` propagation, and `100%` tamper-sensitive `CaseReplayEngine` (`BM-14`). |
| 5 | **Digital twin & outcome prediction** | **Validated & Promoted** (gated domains) | `calibrated_twin.py` refuses `< 3` serial visits. Outcome predictions (`outcome_models.py`) are promoted strictly for Early Visit-2 RECIST 1.1 ORR (`BM-03`: external `Study_4` AUROC `0.8468` vs `0.5205`) and `7/11` TCGA Clinical Age+Stage Cox OS cohorts (`BM-04`: median `C=0.640`). Transcriptomic survival risk remains retired after failing ICGC replication (`-0.003`). |
| 6 | **Hallucination & safety governance** | **Validated & Promoted** | Post-pipeline `evaluate_authoritative_governance` enforces KDIGO renal, hepatic, hematologic, QTc, CPIC (`DPYD`, `UGT1A1`), FDA/DailyMed interaction, and unclear-fusion (`ALK`/`ROS1`/`NTRK`/`NRG1`/`RET`) gates. |
| 7 | **Adaptive dosing & RL policies** | **Sandbox Simulation** | `OncologyGymEnv` DQN/Actor-Critic policies and adaptive vs MTD ODE comparisons run strictly as `SANDBOX_SIMULATION_HYPOTHESIS`. |

## Multimodal & Systems Layers Completed in v2.0

- **Clinical Interoperability (`compute/ingestion/fhir_mcode.py`):** FHIR R4 + mCODE bundle ingestion (`Patient`, `Condition`, `TNM`, `GenomicVariant`, LOINC `Observation`s, `Medication*`) and `DiagnosticReport` export with 11-field `RecordOriginContract`.
- **Genomics & Pharmacogenomics (`compute/genomics/`, `compute/pharmacogenomics/`):** GRCh37/GRCh38 build-locked VCF parser (SNVs, indels, `SVTYPE` CNVs/fusions, `CCF` clonality), separated somatic AMP/ASCO/CAP vs germline ClinVar (`BM-06`), COSMIC v3.4 NNLS with bootstrap 95% CIs (`BM-07`), and empirical GDSC2 IC50s + MoBEM Ridge models (`BM-08`).
- **CellGemma Perturbation (`compute/cell_response/gates.py`):** 6-gate audit (`BM-09`) enforcing native single-cell requirement (`r=0.367 < 0.405` on bulk RNA-seq) and Tahoe-100M exposure labeling.
- **Radiology & Pathology (`compute/imaging/dicom_engine.py`, `compute/pathology/wsi_engine.py`, `compute/mosaic/pathology_comparator.py`):** Explicit/Implicit-VR DICOM Part 10 physical HU/SUV calibration + HIPAA PHI gate + longitudinal RECIST 1.1 (`BM-10`), and Ruifrok–Johnston + `vinid/plip` H&E pathology with patient/slide/hospital-clustered `BM-11` reporting (`DenseNet121` retained on dense external segmentation `0.6759` vs `0.6541` Dice).
- **Live ClinicalTrials.gov v2 Connector & Structure-Aware Retrieval (`compute/trials/live_connector.py`, `hybrid_retriever.py`, `compute/mosaic/hierarchical_retriever.py`):** Official ClinicalTrials.gov REST API v2 sync, SQLite WAL append-only versioning isolated from frozen `BM-13`, un-truncated all-criteria indexing, `STAIR`-inspired hierarchical document retriever, and tri-state `EligibilitySafetyGate`.
- **PERSEPHONE MOSAIC Methodology (`compute/mosaic/`):** Three-graph architecture (`PatientStateGraph`, `BiologicalEvidenceGraph`, `MosaicExecutionDAG`), Bayesian Laplace state estimator with `PatientSpecificCalibrated ==> Identifiable` gate (`Shaw=66.7%`) + split-conformal coverage (`PI80=84.8%/91.2%`, `PI95=98.9%/99.3%`), verified-arm Target-Trial Emulation + Baseline-Only ITT `AIPW` (`OAK` verified `Study_4_Arm_2` Atezolizumab `N=376` vs `Study_4_Arm_1` Docetaxel `N=324`: `ATE=-0.04643`, Manski bounds `[-0.04935, -0.04627]`), `44`-concept `ImmuneConceptBottleneck` (separating AJCC stage cleanly from millimeter burden), `GDSC2AssayRetrievalBaseline`, `Zo1SingleCellOperator`, and `Frozen-Dev-Router-2Way` benchmarked with observed-row masking (zero `nan_to_num`) on `Tahoe-100M` (`EXPERIMENTAL_CANCER_MODEL`; `Zo-1` Unseen-MoA `Systema=0.2812` vs `Ridge 0.1613`). On fixed-landmark Phase III `OAK` (`N=674`), early kinetics + nested CATE + mechanistic features reached `OOF AUROC 0.8597` (`Brier 0.0975`, `ECE 0.0273`) vs clinical baseline (`0.4870`), indistinguishable from Early Kinetics alone (`0.8600`, `CI95 [-0.0034, 0.0031]`), with `LVCF` retained on longitudinal PSA/CT forecasting.
- **Security & Encrypted Case Store (`compute/security/` — Local Research Security Prototype):** HMAC-SHA256 RBAC bearer tokens, AES-256-GCM SQLite case encryption at rest, recursive HIPAA Safe-Harbor identifier rejection, FHIR Safe-Harbor stripping, memory-only browser patient state, and hash-chained access/erasure audit logs (`SECURITY.md`; not clinical/HIPAA certified).
- **Independent Clinician Review (`docs/CLINICIAN_REVIEW_FREEZE.md`):** Frozen and ready for external board-certified specialists (`N >= 200` cases).
