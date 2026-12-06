# PERSEPHONE Master Scientific Evidence Register

> [!IMPORTANT]
> **Immutable Baseline Guarantee:** Frozen candidate `d4630eef42a0e4020cb467bdee094309457156c5` (`main`) and all 28 original benchmark/preregistration artifacts are preserved byte-for-byte (`research/evidence_extensions/BASELINE_FREEZE_d4630ee.json`). Every update below comes from additive external experiments or stricter evidence classification.

## Summary of 14 Benchmark Classifications (`d4630ee` vs PERSEPHONE)

| Benchmark ID | Subsystem | Population | `d4630ee` Verdict | PERSEPHONE Evidence Classification | Impl. Status | Sci. Evidence Status |
|---|---|---|---|---|---|---|
| `BM-01-IAS-INTERCENTER-PSA` | Longitudinal Tumour Forecasting (PSA) | `HUMAN_CLINICAL_COHORT` | `NO_MEANINGFUL_DIFFERENCE` | **`BASELINE_RETAINED`** | `complete` | `inconclusive` |
| `BM-02-LALEH-RECIST-FORECAST` | Longitudinal Solid Tumour RECIST Forecasting | `HUMAN_CLINICAL_COHORT` | `NO_MEANINGFUL_DIFFERENCE` | **`BASELINE_RETAINED`** | `complete` | `inconclusive` |
| `BM-03-EARLY-RECIST-ORR` | Tumour Response Prediction (Early RECIST 1.1 ORR) | `HUMAN_CLINICAL_COHORT` | `SUPERIORITY_DEMONSTRATED` | **`SUPERIORITY_DEMONSTRATED`** | `complete` | `demonstrated` |
| `BM-04-CLINICAL-SURVIVAL-COX` | Clinical Overall Survival Modelling | `HUMAN_CLINICAL_COHORT` | `SUPERIORITY_DEMONSTRATED` | **`EXTERNAL_VALIDATION_PENDING`** | `complete` | `non_inferior` |
| `BM-05-PRECLINICAL-PDXE` | Preclinical Xenograft Clonal & Volume Forecasting | `EXPERIMENTAL_CANCER_MODEL` | `SUPERIORITY_DEMONSTRATED` | **`SUPERIORITY_DEMONSTRATED`** | `complete` | `demonstrated` |
| `BM-06-GENOMIC-ALTERATION-PRECISION` | Genomic Variant & Fusion-Driver Interpretation | `MOLECULAR_GENOMIC_REFERENCE` | `SUPERIORITY_DEMONSTRATED` | **`NON_INFERIORITY_DEMONSTRATED`** | `complete` | `non_inferior` |
| `BM-07-COSMIC-SIGNATURE-NNLS` | Mutational Signature Deconvolution | `HUMAN_CLINICAL_COHORT` | `NON_INFERIORITY_DEMONSTRATED` | **`NON_INFERIORITY_DEMONSTRATED`** | `complete` | `non_inferior` |
| `BM-08-GDSC2-CELL-DRUG-RESPONSE` | Preclinical Cell-Line Drug Sensitivity | `EXPERIMENTAL_CANCER_MODEL` | `SUPERIORITY_DEMONSTRATED` | **`SUPERIORITY_DEMONSTRATED`** | `complete` | `demonstrated` |
| `BM-09-CELLGEMMA-6GATE-AUDIT` | CellGemma Single-Cell Perturbation & Assay Bridge | `EXPERIMENTAL_CANCER_MODEL` | `INSUFFICIENT_EVIDENCE` | **`GATED_EXPERIMENTAL`** | `complete` | `insufficient` |
| `BM-10-RADIOLOGY-DICOM-RECIST` | Radiology DICOM Calibration & Longitudinal RECIST 1.1 | `RADIOLOGY_PATHOLOGY_COLLECTION` | `SUPERIORITY_DEMONSTRATED` | **`EXTERNAL_VALIDATION_PENDING`** | `complete` | `non_inferior` |
| `BM-11-PATHOLOGY-CYTO-TISSUE` | Digital Pathology, Whole-Slide Segmentation & Cross-Scanner Generalisation | `RADIOLOGY_PATHOLOGY_COLLECTION` | `SUPERIORITY_DEMONSTRATED` | **`NO_MEANINGFUL_DIFFERENCE`** | `complete` | `inconclusive` |
| `BM-12-EVIDENCE-SHORTLIST-SAFETY-V6` | Clinical Evidence Shortlist, Resistance & Safety Gate (v6) | `MOLECULAR_GENOMIC_REFERENCE` | `SUPERIORITY_DEMONSTRATED` | **`SUPERIORITY_DEMONSTRATED`** | `complete` | `demonstrated` |
| `BM-13-TRIAL-CRITERION-ELIGIBILITY` | Clinical Trial Protocol Extraction & Tri-State Patient Eligibility | `MOLECULAR_GENOMIC_REFERENCE` | `SUPERIORITY_DEMONSTRATED` | **`NO_MEANINGFUL_DIFFERENCE`** | `complete` | `inconclusive` |
| `BM-14-PROVENANCE-REPLAY-INTEGRITY` | PERSEPHONE OS Replay, Provenance & Governance Integrity | `MOLECULAR_GENOMIC_REFERENCE` | `SUPERIORITY_DEMONSTRATED` | **`NON_INFERIORITY_DEMONSTRATED`** | `complete` | `demonstrated` |

## Distribution by Scientific Classification

- **`BASELINE_RETAINED`:** `2` / `14` benchmarks
- **`EXTERNAL_VALIDATION_PENDING`:** `2` / `14` benchmarks
- **`GATED_EXPERIMENTAL`:** `1` / `14` benchmarks
- **`NON_INFERIORITY_DEMONSTRATED`:** `3` / `14` benchmarks
- **`NO_MEANINGFUL_DIFFERENCE`:** `2` / `14` benchmarks
- **`SUPERIORITY_DEMONSTRATED`:** `4` / `14` benchmarks

## Resolution of the 15th Product-Contract Item (`Workstream O`)

- **Items 1–14 (Engineering, Multimodal Ingestion, Provenance, External Benchmarks, Security/RBAC/AES-256-GCM):** `complete` (`14/14`).
- **Item 15 (`Workstream O` — Blinded Multi-Specialist External Human Clinician Review):** Formally recorded as **`EXTERNAL_CLINICIAN_REVIEW_PENDING`** (`implementation_status: complete` for the scoring & blinding harness `scripts/score_clinician_benchmark.py`; `scientific_evidence_status: insufficient` until `>= 2` external board-certified medical oncologists, `1` molecular pathologist, and `1` oncology pharmacist complete blinded review of `>= 200` de-identified cases). Per Principle 1 & Principle 4, AI-simulated clinician sign-off is strictly prohibited.

