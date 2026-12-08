# PERSEPHONE: Predictive Evolutionary Reasoning System for Explainable Precision Healthcare & Oncology Network Engine

PERSEPHONE is an evidence-grounded precision oncology decision-support platform. Rather than treating cancer as a static diagnosis, the system mathematically models tumors as dynamic, evolving biological processes characterized by clonal selection, mutation drift, and therapeutic resistance.

---

## 1. Overview
PERSEPHONE is a reproducible, evidence-grounded multimodal precision-oncology research platform built under a single **Master Implementation & Completion Contract** ([`docs/PROJECT_ROADMAP.md`](./docs/PROJECT_ROADMAP.md), [`docs/PRODUCT_SPECIFICATION.md`](./docs/PRODUCT_SPECIFICATION.md)). It coordinates a **20-Agent Council** across **5 Intelligence Planes** through a wave-parallel `PersephoneKernel` DAG scheduler, combining longitudinal patient calibration, somatic genomic & mutational-signature analysis, retrieval-first clinical evidence verification, radiology/pathology engines, and deterministic safety governance.

---

## 2. Scientific Provenance & Epistemic Separation

PERSEPHONE enforces strict separation across **4 non-pooled population categories** (`backend/python/compute/common/provenance_contract.py`) with zero synthetic patient contamination in active datasets, calibration, or benchmarks:

| Population Category | Verified Datasets & Assets | Epistemic & Governance Boundary |
| :--- | :--- | :--- |
| **`HUMAN_CLINICAL_COHORT`** | • Canadian IAS Prostate Cohort ($N=90$, Bruchovsky 2006 / Tanaka 2010)<br>• Multi-Trial Solid Tumour CT Series ($N=1,472$, Ghaffari Laleh et al. 2022)<br>• TCGA Pan-Cancer Clinical & MC3 Somatic Cohorts ($N=11,160$ CDR; $N=584$ TCGA-OV extract) | • SHA-256 verified real human longitudinal & survival cohorts<br>• Patient-calibrated twin requires $\ge 3$ serial visits; uncalibrated ODE runs are quarantined as `SANDBOX_SIMULATION_HYPOTHESIS` |
| **`EXPERIMENTAL_CANCER_MODEL`** | • Novartis PDXE Xenografts ($277$ models, $4,705$ curves, Gao et al. 2015)<br>• Sanger GDSC2 Release 8.4 ($286$ drugs $\times 969$ lines) + DepMap 24Q4<br>• CellGemma (`google/cellgemma-e4b`) + Tahoe-100M metadata | • Preclinical mouse xenograft and *in vitro* cell-line measurements only — never presented as human clinical predictions<br>• CellGemma is gated behind a 6-gate validator (`BM-09`) and quarantined from simulator kill rates |
| **`MOLECULAR_GENOMIC_REFERENCE`** | • COSMIC v3.4 SBS96 Matrix, CIViC (CC0), MOAlmanac (CC BY 4.0), CGI Biomarkers, OncoKB Gene List, OpenFDA/DailyMed, CPIC, ClinicalTrials.gov (`verified_trials.json`) | • Snapshot-hashed reference knowledge bases with separated somatic AMP/ASCO/CAP tiering vs germline ClinVar pathogenicity |
| **`RADIOLOGY_PATHOLOGY_COLLECTION`** | • Explicit/Implicit-VR DICOM Part 10 + RECIST 1.1 Engine<br>• UCI WDBC Cytopathology ($N=569$), PCAWG/CPTAC-3 Tissue Cohorts, Human Protein Atlas v25 IHC | • Calibrated physical spacing (`mm`), HIPAA Safe-Harbor PHI rejection, and Ruifrok–Johnston H&E optical density stain deconvolution with OOD glass refusal |

---

## 3. Platform Capabilities & Core Features

Across its 20 development phases, PERSEPHONE delivers a comprehensive clinical workstation:

- **Clonal Population Dynamics (Phase 2):** Models Darwinian competition between Treatment-Sensitive ($S_S$) and Treatment-Resistant ($S_R$) tumor clones using competitive Lotka-Volterra equations solved via Runge-Kutta 4th order (RK4) integration, embedding resistance fitness costs ($\alpha_2 < \alpha_1$).
- **Regimen Scenario Simulator (Phase 2, 17):** Evaluates prospective dosing strategies, displaying comparative deltas for Time-to-Progression (TTP), cumulative drug exposure, and toxicity.
- **Biomedical Knowledge Graph & Graph-RAG v2 (Phase 3, 8):** Zero-dependency HTML5 Canvas 2D force-directed layout engine with depth-first pathfinding, paired with hybrid vector-graph retrieval and clinical grounding gates.
- **Deterministic Rule-Based Decision Pipeline (Phase 4, 11, 17–20):** Sequences clinical deliberation across 22 specialized rule-based modules coordinated via Directed Acyclic Graphs (DAG) and blackboard state contracts (no external LLMs).
- **Multi-Omics Feature Store (Phase 6, 13):** Curated schemas and quality control for TCGA, CCLE, GDSC, ClinVar, and DrugBank, integrated with Non-Negative Least Squares (NNLS) deconvolution against COSMIC v3.4 SBS signatures.
- **Reinforcement Learning Optimization (Phase 9):** `OncologyGymEnv` supporting DQN training loops and Actor-Critic policy evaluations for adaptive dosing holiday discovery.
- **Model Calibration & Uncertainty Bands (Phase 10):** Parametric bootstrap uncertainty quantification for numerical trajectories.
- **Clinical Trials Intelligence (Phase 14):** Biomarker and cancer lineage matching grounded in verified ClinicalTrials.gov protocols with automated protein change normalization (`p.Gly12Asp` $\to$ `G12D`) and negative screening logic.
- **Longitudinal Monitoring & Response Kinetics (Phase 15, 16):** RECIST 1.1 radiographic tumor burden tracking, molecular lead-time forecasting, and resistance escape velocity modeling.
- **Clinical Governance & Deterministic Abstention (Phase 19):** Rule engines evaluating KDIGO 2024 (renal), CTCAE v5.0 (toxicity), and CPIC guidelines, with strict reason-coded abstention and Multimodal Discordance Index verification.
- **PERSEPHONE OS Kernel & Control Plane (Phase 20):** Five-plane intelligence architecture, thread-safe `BlackboardMemory`, `OSEventBus` reactive streams, cryptographic `ProvenanceLedger`, SHA-256 sealed `ExperimentManifest`, and high-precision `CaseReplayEngine` (RMSE < 1e-4).

---

## 4. Systems Architecture

PERSEPHONE structures clinical intelligence across **5 Coordinated Intelligence Planes** orchestrated by the **PERSEPHONE OS Kernel**:

```
+=============================================================================+
|                             PERSEPHONE OS KERNEL                            |
|        [PersephoneKernel]   [BlackboardMemory]   [OSEventBus]   [Ledger]     |
+=============================================================================+
        │                   │                   │                   │
        ▼                   ▼                   ▼                   ▼
┌─────────────────┐ ┌─────────────────┐ ┌─────────────────┐ ┌─────────────────┐
│     PATIENT     │ │   SCIENTIFIC    │ │    CLINICAL     │ │    EVIDENCE     │
│  INTELLIGENCE   │ │  INTELLIGENCE   │ │  INTELLIGENCE   │ │  INTELLIGENCE   │
│      PLANE      │ │      PLANE      │ │      PLANE      │ │      PLANE      │
├─────────────────┤ ├─────────────────┤ ├─────────────────┤ ├─────────────────┤
│ • Twin Profiles │ │ • RK4 Simulator │ │ • Pharmacogen.  │ │ • Graph-RAG v2  │
│ • Telemetry IoT │ │ • Lotka-Volterra│ │ • Drug Resolver │ │ • Trials Matcher│
│ • Patient Data  │ │ • NNLS Signatures││ • Response Pred.│ │ • NCCN Guidelines│
│ • Longitudinal  │ │ • RL Optimizer  │ │ • Resistance Map│ │ • Merkle Lineage│
└─────────────────┘ └─────────────────┘ └─────────────────┘ └─────────────────┘
        │                   │                   │                   │
        └───────────────────┴─────────┬─────────┴───────────────────┘
                                      ▼
                        ┌───────────────────────────┐
                        │     GOVERNANCE PLANE      │
                        ├───────────────────────────┤
                        │ • KDIGO 2024 / CTCAE v5.0 │
                        │ • CPIC Guidelines Rules   │
                        │ • Clinical Abstention     │
                        │ • Discordance / ECE Score │
                        └───────────────────────────┘
                                      │
                                      ▼
                        ┌───────────────────────────┐
                        │   CLINICAL RECOMMENDATION │
                        │ (SUPPORTED/CAUTION/ABSTAIN│
                        └───────────────────────────┘
```

A detailed systems specification is available in the [ARCHITECTURE.md](./docs/ARCHITECTURE.md) blueprint.

---

## 5. Workstation UI Panels

The clinical workstation comprises 16 interactive panels mounted in the DTOE interface:
1. **DTOE Workstation (Tab 1):** Active patient simulation cards, biometric streams, CA-125 biomarkers. [View DTOE Mockup](./docs/screenshots/DTOE.png)
2. **Simulation Lab (Tab 2):** Runge-Kutta numerical trajectories comparing MTD and Adaptive regimens. [View Simulator Mockup](./docs/screenshots/SimulationLab.png)
3. **Knowledge Graph Explorer (Tab 3):** Mutation-to-drug-to-trial relational maps and DFS path tracing. [View Graph Explorer Mockup](./docs/screenshots/GraphExplorer.png)
4. **Tumor Board Console (Tab 4):** Stateful rule-based decision pipeline DAG execution and typewriter logs. [View Tumor Board Mockup](./docs/screenshots/TumorBoard.png)
5. **Clinical Memory Workspace (Tab 5):** In-memory TF-IDF concept retrieval and audit trail inspection.
6. **Patient Simulation Profile Biobank (Tab 6):** Reference cell line and clinical cohort multi-omics feature stores.
7. **Evidence Graph-RAG (Tab 7):** Hybrid vector and graph semantic query interface.
8. **Policy Optimization (Tab 8):** Reinforcement learning training reward curves and policy actions.
9. **Clinical Validation (Tab 9):** Calibration curves and parametric bootstrap confidence intervals.
10. **Clinical AI Runtime (Tab 10):** Provider middleware telemetry, rate limits, and health status.
12. **Genomic Intelligence (Tab 12):** COSMIC mutational signature deconvolution and variant tiering.
13. **Clinical Trials (Tab 13):** Verified ClinicalTrials.gov search and biomarker eligibility screening.
14. **Clinical Monitoring (Tab 14):** Longitudinal RECIST 1.1 tumor kinetics and molecular lead-time forecasting.
15. **Response Intelligence (Tab 15):** Multimodal response classification and resistance escape predictions.
16. **Regimen Scenario Lab (Tab 16):** Multi-arm synthetic cohort simulation and regimen scenario assumption audit.
17. **Research Intelligence (Tab 17):** Clinical guideline compliance, contradiction detection, and SHA-256 provenance.
18. **Clinical Governance (Tab 18):** Deterministic safety gates (KDIGO, CTCAE, CPIC) and abstention logs.
19. **PERSEPHONE OS Cockpit (Tab 19):** Kernel telemetry, blackboard inspection, event bus log, and manifest replay.

---

## 6. Installation & Environment

### Prerequisites
- **Node.js**: `v18.16.0` or higher (`v20` recommended)
- **Python**: `3.12+` with PyTorch (CPU-only build is sufficient)

Full environment matrix and reproducibility checklists are maintained in [REPRODUCIBILITY.md](./docs/REPRODUCIBILITY.md).

---

## 7. Running Locally

### With Docker
```bash
docker compose up --build
```
This starts the Python compute runtime and the Node gateway, and serves the dashboard on [http://localhost:3000](http://localhost:3000). Add `--profile llm` to also start Ollama, then pull a model with `docker compose exec ollama ollama pull gpt-oss:20b`. Settings are listed in [`.env.example`](./.env.example).

### Without Docker
Start the Python runtime (`PYTHONPATH=. python backend/python/app.py`) and the gateway (`node backend/node/server.js`), then open [http://localhost:3000](http://localhost:3000).

Both servers listen on loopback (`127.0.0.1`) by default. Optional strict bearer-token RBAC (`researcher`, `clinician_reviewer`, `admin`) is enabled with `PERSEPHONE_REQUIRE_AUTH=1`, and persisted cases are encrypted at rest with AES-256-GCM (`backend/python/compute/security/case_store.py`). PERSEPHONE is a research platform, not a cleared clinical medical device.

### Running the End-to-End Test & Verification Suites
To execute the comprehensive verification suites (`node tests/run-tests.js`), both the Python Scientific Computing Runtime (SCR) and Node gateway must be active:

1. **Install Python dependencies:**
   ```bash
   pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu
   pip install -r backend/python/requirements.lock
   ```
2. **Start Python SCR (Port 5000):** the two folder settings keep the suites' training runs out of the tracked checkpoints and run folders.
   ```bash
   PERSEPHONE_CHECKPOINT_DIR=/tmp/persephone/checkpoints PERSEPHONE_RUNS_DIR=/tmp/persephone/runs PYTHONPATH=. python backend/python/app.py
   ```
3. **Start Node Gateway (Port 3000):**
   ```bash
   node backend/node/server.js
   ```
4. **Execute Verification Suites:**
   ```bash
   # Python scientific unit & validation tests
   python -m pytest backend/python/tests -q

   # Node end-to-end integration and verification suite
   node tests/run-tests.js
   ```

---

## 8. Development Roadmap

## 8. Master Completion Contract & External Benchmarks

All **14 technical & external validation workstreams (Workstreams A–N)** are implemented, benchmarked, and enforced in CI (`research/results/master_benchmark_portfolio.md`), and **Workstream O (Independent Multi-Specialist Clinician Review)** is frozen and packaged for external board-certified specialists ([`docs/CLINICIAN_REVIEW_FREEZE.md`](./docs/CLINICIAN_REVIEW_FREEZE.md)):
- **Workstreams A–D (Provenance, OS Kernel & Unified 14-Benchmark Registry):** 11-field `RecordOriginContract`, run-scoped Merkle provenance + wave-parallel DAG scheduler + `100%` tamper-sensitive `CaseReplayEngine` (`BM-14`), and SHA-256-locked `BenchmarkRegistry` (`BM-01`..`BM-14`).
- **Workstreams E–F (Calibrated Twin & Validated Outcome Models):** Serial calibration (`>= 3` visits) with honest `LVCF` retention on solid-tumour CT diameters (`BM-02`), promoted Visit-2 RECIST 1.1 Early ORR (`BM-03`: external `Study_4` AUROC `0.8468` vs `0.5205`), and promoted Pan-Cancer Clinical Cox OS across `7/11` TCGA cohorts (`BM-04`).
- **Workstreams G–J (Genomics, CellGemma 6-Gate Quarantine, Evidence v6 & Trials):** Build-checked GRCh37/38 VCF + somatic/germline separation (`BM-06`), COSMIC v3.4 NNLS (`BM-07`), empirical GDSC2 IC50s (`BM-08`), CellGemma 6-gate audit (`BM-09`), fresh non-overlapping CGI/CPIC v6 safety evaluation (`BM-12`: `0.0%` vs `20.0%` unsafe), and criterion-level trial matching (`BM-13`).
- **Workstreams K–N (DICOM/RECIST, Pathology, FHIR/mCODE & Local Security Prototype):** Calibrated DICOM Part 10 + RECIST 1.1 (`BM-10`), Ruifrok–Johnston H&E + `vinid/plip` pathology (`BM-11`), FHIR R4 / mCODE identifier-stripped ingestion, HMAC-SHA256 scoped RBAC across SCR/gateway, and AES-256-GCM encrypted de-identified case storage (`SECURITY.md`: local research prototype only).
- **ClinicalTrials.gov Live Operational Connector (`9866bbd`):** Isolated REST API v2 (`/api/v2/*`) protocol sync, SQLite/WAL `live_protocol_versions`, full all-criteria BM25 + `all-MiniLM-L6-v2` + RRF + `BAAI/bge-reranker-base` hybrid retriever (`Recall@10=0.8923`, `NDCG@10=0.9346` across `72` live oncology protocols), and tri-state `EligibilitySafetyGate` (`0/80` silent false-eligible on incomplete records).
- **PERSEPHONE MOSAIC v2 & Cellular Response Intelligence:** Integrates strict 8-stage `PatientStateGraph`, `BiologicalEvidenceGraph`, `MosaicExecutionDAG`, Laplace `BayesianStateEstimator` (`PatientSpecificCalibrated ==> Identifiable`, `Shaw=66.7%`, split-conformal `PI80=84.8%/91.2%`, `PI95=98.9%/99.3%`, retaining `LVCF` on longitudinal forecasting), verified-arm Target-Trial Emulation + Baseline-Only ITT `AIPW` (`Study_4` `OAK` Docetaxel `N=324` vs Atezolizumab `N=376`: `ATE=-0.04643`, 95% CI `[-0.10811, 0.01526]`, Manski bounds `[-0.04935, -0.04627]`), `44`-concept `ImmuneConceptBottleneck`, and fixed-landmark Phase III `OAK` early-kinetics ablation (`N=674`, `15` early dropouts, `OOF AUROC=0.8597`, `Brier=0.0975`, `ECE=0.0273` vs clinical baseline `0.4870` and Early-Kinetics Specialist `0.8600`). Under `EXPERIMENTAL_CANCER_MODEL` (`clinical_translation_allowed: False`), real `Tahoe-100M` (`15,077` inside-fold genes, exact observed-row masking with zero `nan_to_num`) shows `Zo1SingleCellOperator` (`arXiv:2612.04139` Sec 4) wins Unseen-MoA structure-only transfer (`Pearson=0.3978`, `Systema=0.2812` vs `Ridge 0.1613`, MoA-clustered `CI95 [0.0958, 0.1382]`) and outperforms `google/cellgemma-e4b` (`POTENTIALLY_TRAINING_EXPOSED_IN_TAHOE_100M`; `0.3161` vs `0.0819`, paired `CI95 [0.1961, 0.2661]`) across `16` GPU-evaluated `A549` conditions alongside `Frozen-Dev-Router-2Way` (`0.3239`).

Refer to [`PROJECT_ROADMAP.md`](./docs/PROJECT_ROADMAP.md), [`VISION_ALIGNMENT.md`](./docs/VISION_ALIGNMENT.md), [`EXTERNAL_VALIDATION_REPORT.md`](./EXTERNAL_VALIDATION_REPORT.md), [`MOSAIC_V2_CORRECTED_REPORT.md`](./research/evidence_extensions/mosaic_v2/MOSAIC_V2_CORRECTED_REPORT.md), [`CELLULAR_RESPONSE_BENCHMARK_REPORT.md`](./research/evidence_extensions/cellular_benchmark/CELLULAR_RESPONSE_BENCHMARK_REPORT.md), and the preserved historical v1 report [`MOSAIC_INTEGRATED_EVALUATION_REPORT.md`](./research/evidence_extensions/mosaic/MOSAIC_INTEGRATED_EVALUATION_REPORT.md) for the complete evidence audit.

---

## 9. Research Contributions
<!-- validation-metrics:start (generated by scripts/sync_readme_metrics.py) -->
- **Clonal Competition Model, Tested Retrospectively (Phase 3):** Models Lotka-Volterra competition between drug-sensitive and resistant subpopulations under treatment, fitted to longitudinal PSA from the Canadian Intermittent Androgen Suppression (IAS) trial (Bruchovsky et al., 2006; Tanaka et al., 2010). Predicting Cycle 2 from Cycle 1 in 85 evaluable patients, median log-PSA RMSE is 1.517, compared with: LVCF 2.213 (significantly lower error, p < 0.001); Linear Extrapolation 2.843 (significantly lower error, p < 0.001); Single Exponential 1.647 (no significant difference, p = 0.16). In simulation only, across 89 patients, adaptive therapy lengthens median time to progression by +33.5 days (IQR +18.0 to +56.0) with 42.9% less drug, and is longer in 94.4% of patients. This comes from the model's assumptions, including an assumed carrying capacity and no mutation from sensitive to resistant cells. It is not clinical evidence that adaptive therapy is better. Methods and identifiability results are in [`phase3_report.md`](./research/results/phase3_report.md).
<!-- validation-metrics:end -->
- **Clinical Evidence Agent & Safety Gate (Phase 4):** Reads variants as structured findings and drugs through RxNorm, then checks each recommendation against biomarker, total daily dose, allergy, interaction, organ function and CPIC rules in [`safety_rules.json`](./datasets/knowledge/safety_rules.json). `scripts/verify_safety_rules.py` checks those rules against live DailyMed, RxNorm and CPIC records. A rejected recommendation is replaced by an abstention, never by an automatic substitute. **This has no clinical validation:** the rules were compiled by the developer and have not had clinician review, and the 30-case [`ai_eval_report.md`](./research/results/ai_eval_report.md) is a rules-only regression test, with no LLM, on cases written alongside the rules. A blind clinician benchmark ([`tests/clinician_benchmark/`](./tests/clinician_benchmark/README.md)) is set up but has not been run. An LLM comparison has been run with one local model on those same developer-written cases ([`report.md`](./research/results/llm_gate_evaluation/report.md)). Two local models, llama3:8b and qwen2.5:7b, were compared on 70 held-out cases keyed on FDA labelling, under a design written in advance; llama3:8b stayed the default ([`model_comparison.md`](./research/results/model_comparison.md)). On 51 further held-out cases keyed on the Cancer Genome Interpreter, the pipeline with llama3:8b gave far fewer unsafe answers than gpt-oss:20b on its own (2% against 39%) but was not shown to give more appropriate ones (53% against 37%, interval −7 to +34 points), and it did worse outside BCR::ABL1; by the rule written in advance gpt-oss:20b is now the default local model ([`head_to_head_cgi.md`](./research/results/head_to_head_cgi.md)). A hybrid neural ODE (Lotka–Volterra plus a learned correction) forecast cycle-2 PSA better than Lotka–Volterra alone on 41 held-out patients from the IAS trial cohorts, under a design written in advance; it did not beat a single-exponential baseline there ([`hybrid_ode.md`](./research/results/hybrid_ode.md)). In a second test written in advance, on cycle 3, that hybrid stacked with the single exponential had lower mean error than the single exponential alone on 31 held-out patients (−0.45 log-PSA RMSE, 95% interval −0.84 to −0.09), though it was better for only 18 of the 31 ([`next_cycle.md`](./research/results/next_cycle.md)). On a second cohort, 1,472 lung and bladder cancer patients from five atezolizumab trials (public data of Ghaffari Laleh et al. 2022), the same recipe applied to lesion diameter did not beat holding the last measurement flat: −0.0007 (95% interval −0.0024 to +0.0009) on 292 held-out patients ([`tumor_size.md`](./research/results/tumor_size.md)). Across six cancer types in patient-derived xenografts (277 tumour models, Gao et al. 2015), the stack did beat the last value on 99 held-out tumour models: −0.122 (95% interval −0.145 to −0.099), better for 84 of 99 and within every cancer type; telling it which drug was given made it worse, and it did not reliably carry to an unseen cancer type ([`pdx.md`](./research/results/pdx.md)). CellGemma, a cell-response model, was tested before use: its input check found that bulk cell-line RNA-seq does not work as its input (agreement with single-cell input 0.37, below its own seed-to-seed 0.51), so it was kept out of the forecasting models and its predictions appear only as labelled hypotheses, never evidence ([`cellgemma.md`](./research/results/cellgemma.md)). Data sources, approaches and the plan are in [`DATA_SOURCES_AND_PLAN.md`](./docs/DATA_SOURCES_AND_PLAN.md). An engineering review of strengths, gaps and what was fixed is in [`ENGINEERING_REVIEW.md`](./docs/ENGINEERING_REVIEW.md). Published results for context are in [`benchmark_comparison.md`](./research/results/benchmark_comparison.md).
- **Evidence-Grounded Recommendation Score:** Defines an audit-ready scoring model (0–100) combining clinical trial records, publication PMIDs, and safety clearances.
- **Deterministic Multi-Plane Governance:** Implements a comprehensive set of safety rules derived from KDIGO, CTCAE, and CPIC guidelines with formal clinical abstention semantics (`SUPPORTED`, `CAUTION`, `ABSTAIN`).
- **Cryptographic Provenance Lineage:** Establishes SHA-256 hash chains for every clinical claim and recommendation, backed by SHA-256 experiment manifest seals.

---

## 10. Tech Stack
- **Core Workstation:** HTML5, CSS3, Vanilla ES6 JavaScript (zero-dependency).
- **Backend Runtime:** Python 3.12 (Scientific Compute Runtime on the standard library `http.server`), PyTorch, NumPy, SciPy.
- **Gateway & Networking:** Node.js native HTTP stream and reverse proxy.
- **Verification Harness:** Native Node assertions and Python `pytest`.
- **Orchestration:** Directed Acyclic Graph state models and Blackboard memory patterns.

---

## 11. License
PERSEPHONE is released under the [MIT License](./LICENSE).

The MIT License covers PERSEPHONE's own code. Two evidence snapshots in `tests/` keep their sources' terms:

- `tests/independent_benchmark_v2/moalmanac_snapshot.json`, from the [Molecular Oncology Almanac](https://moalmanac.org) database, is under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its credit and citation are in [that folder's README](./tests/independent_benchmark_v2/README.md#data-license-and-credit).
- `tests/independent_benchmark/civic_snapshot.json`, from [CIViC](https://civicdb.org), is public domain under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
