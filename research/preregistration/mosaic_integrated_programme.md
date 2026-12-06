# Preregistration: PERSEPHONE MOSAIC Integrated Completion Programme

- **Methodology ID:** `PERSEPHONE-MOSAIC-INTEGRATED-V1`
- **Project:** `PERSEPHONE`
- **Guiding Rule:** Every subsystem is evaluated on independent real human or measured preclinical cohorts without pooling populations, tuning on held-out sets, or suppressing negative results. Simpler baselines are retained wherever MOSAIC fails to exceed them.

## 1. Non-Pooled Populations & Cohorts
1. **Human Longitudinal IAS Prostate Cohort (`HUMAN_CLINICAL_COHORT`):**
   - Training/Fit: `data/ias_bruchovsky/Bruchovsky_et_al` ($N=75$) Cycle 1 -> future Cycle 2; External Transfer: `data/ias_bruchovsky/Shaw_et_al` ($N=15$).
   - Unseen future visits strictly held out from MAP + Laplace identifiability fitting.
2. **Human Solid-Tumour Immunotherapy & Chemotherapy Trials (`HUMAN_CLINICAL_COHORT`):**
   - `data/tumor_growth_laleh/pcbi.1009822.s006.xlsx` (`Study_1`, `Study_2` `POPLAR`, `Study_3` `BIRCH`) for development -> held-out Phase III `Study_4` (`OAK`, $N=701$ NSCLC, atezolizumab vs docetaxel) & `Study_5` (`IMvigor210` urothelial).
   - Endpoints: (a) Future CT lesion size trajectory (`LVCF` vs `Single Exponential` vs `BayesianStateEstimator`), (b) Phase III Causal `AIPW ATE` & Overlap/E-Value, (c) Integrated 4-configuration ablation on subsequent RECIST `>= 30%` response & calibration (`AUROC`, `Brier`, `ECE`).
3. **Human Pan-Cancer Immune & Clinical Cohorts (`HUMAN_CLINICAL_COHORT` + `MOLECULAR_GENOMIC_REFERENCE`):**
   - `data/tumor_intelligence/genomics/cdr.tsv` + paired tumor RNA-seq (`expression/{BLCA,SKCM,LUAD,LUSC,KIRC}.tsv.gz`), deterministic 70/30 patient split, plus leave-one-cancer-out transfer.
   - Compares `Clinical-Only (Age+Stage)` vs `Single-Biomarker (CD274)` vs `MOSAIC 44-Concept Immune Bottleneck`.
4. **Preclinical Perturbation Models (`EXPERIMENTAL_CANCER_MODEL`):**
   - `data/gdsc/GDSC2_fitted_dose_response_24Jul22.csv` + `GF_PANCAN_nomedia_mobem.csv` + `data/tahoe/drug_metadata.parquet`.
   - Strictly separated tasks: (A) Known drug in unseen `COSMIC_ID` lines, (B) Unseen held-out drugs in known cell lines, (C) `Tahoe-100M` drug-overlap split; abstains when cosine similarity `< 0.35`.
5. **Digital Pathology (`RADIOLOGY_PATHOLOGY_COLLECTION`) & Trial Retrieval (`MOLECULAR_GENOMIC_REFERENCE`):**
   - Patient-, slide-, and hospital-clustered `BM-11` audit (`bcss`), plus `THREADS`/`PRISM2` availability audit.
   - Un-truncated all-criteria & `STAIR`-inspired hierarchical document retrieval across live ClinicalTrials.gov v2 records.

## 2. Promotion / Retention Rules
- **Win / Promoted:** Positive held-out improvement with calibrated uncertainty (`Brier`/`ECE`/`coverage`) and clear abstention on unidentifiable or out-of-overlap cases.
- **Baseline Retained:** Wherever `LVCF`, `Single Exponential`, `Logistic`, or `DenseNet121` matches or outperforms MOSAIC (e.g., CT tumour size `LVCF`), retain the simpler baseline honestly.
