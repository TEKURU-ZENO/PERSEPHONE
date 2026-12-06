# PERSEPHONE Data Provenance, Licensing & Zero-Synthetic Audit

- **Policy:** `REAL_WORLD_EVIDENCE_ONLY_NO_SYNTHETIC_CLINICAL_RECORDS`
- **Synthetic Contamination Verification:** Legacy demo records (`patient-a..c`, `Elena Rostova`, `Marcus Vance`), fabricated ClinVar `VCV000000000`, fabricated DrugBank `INVEST-G12D-01`, and hash-generated IC50s are blocked at runtime by `provenance_contract.py` and `case_store.py`.

## 1. Core Registered Datasets (`datasets/registry/datasets.json`)

| Dataset ID | Name | Population Category | Version | Primary SHA-256 | License |
|---|---|---|---|---|---|
| `TCGA` | TCGA Pan-Cancer Clinical Data Resource & MC3 Somatic Atlas | `HUMAN_CLINICAL_COHORT` | `GDC-PanCanAtlas-2018` | `a5e704158bb5c51cded8a368accd999dfb259d428e88bbb0c4386078c5df9617` | NCI GDC Open-Access Tier |
| `IAS_PROSTATE` | Canadian Intermittent Androgen Suppression (IAS) Cohort (Bruchovsky & Shaw) | `HUMAN_CLINICAL_COHORT` | `Bruchovsky-2006-Tanaka-2010` | `8db703a4a8290b49535ce1975f67922334e1a1118a9b56618bcd635d4b4c87c6` | Public academic clinical research deposit |
| `LALEH_RECIST` | Ghaffari Laleh et al. 2022 Multi-Trial Solid Tumour RECIST Cohort | `HUMAN_CLINICAL_COHORT` | `PLOS-Comput-Biol-2022-S1` | `ffca72e8b9a54129d2245c315ba89d8169e63dbd2c971119a63f454e5fe63e3d` | CC BY 4.0 |
| `CCLE` | Broad DepMap 24Q4 Cancer Cell Line Encyclopedia Transcriptomics | `EXPERIMENTAL_CANCER_MODEL` | `24Q4` | `b97570d8b87ad2efada44d6ea38275b07eac24eea921c0fe1a34bba35fb8bb93` | CC BY 4.0 |
| `GDSC` | Sanger Genomics of Drug Sensitivity in Cancer (GDSC2 Release 8.4) | `EXPERIMENTAL_CANCER_MODEL` | `8.4-24Jul22` | `9d6dc82b9a072bb00b6139dcd6c4c11de1e047f210382fb726e92ab8dd0eae2a` | Sanger Open Research Terms |
| `NOVARTIS_PDXE` | Gao et al. 2015 Nature Medicine Patient-Derived Xenograft Encyclopedia | `EXPERIMENTAL_CANCER_MODEL` | `NatMed-2015-S2` | `c4b9a6903a4d1f76e3ddca4199039776d56bb99970aa5b7abe4f3abd732a0c6d` | Publisher academic supplement terms (downloaded locally, not redistributed) |
| `TAHOE_100M` | Tahoe-100M Single-Cell Perturbation Reference & Metadata | `EXPERIMENTAL_CANCER_MODEL` | `2025.1` | `7a04c7a6611e74c92253163b994ff0a47191928ee7511f1c2ca508cee0e79f28` | Apache-2.0 / CC BY 4.0 |
| `COSMIC_SBS96` | COSMIC Mutational Signatures v3.4 GRCh38 Reference | `MOLECULAR_GENOMIC_REFERENCE` | `3.4-GRCh38` | `f9150fe1f39ee695c215d171255c1d8ab893634c03e7e8f16b3e73cdedc91de4` | COSMIC Academic / Non-Commercial Reference |
| `CIVIC_MOALMANAC_CGI` | Curated Clinical Actionability Snapshots (CIViC, MOAlmanac, CGI) | `MOLECULAR_GENOMIC_REFERENCE` | `2026-Locked-Snapshots` | `01d1a115839043a3ead0a8a9ce404f6bbc7229de84a6d511b579e450a1f78ef4` | CC0 1.0 (CIViC & CGI) / CC BY 4.0 (MOAlmanac) |
| `WDBC_HPA_PATHOLOGY` | UCI Breast Cytopathology Morphometry (WDBC) & Human Protein Atlas v25 IHC | `RADIOLOGY_PATHOLOGY_COLLECTION` | `UCI-WDBC-1995+HPA-v25` | `d606af411f3e5be8a317a5a8b652b425aaf0ff38ca683d5327ffff94c3695f4a` | CC BY 4.0 |

## 2. New External Benchmark Datasets (`BM-11` & `BM-13`)

| Dataset ID | Source & Citation | Population Category | Records / Splits | SHA-256 Manifest / Artifact | License |
|---|---|---|---|---|---|
| `BCSS_TCGA_BRCA_WSI` | `nabil-m/bcss` (`@bc7c13d`), Amgad et al. *Bioinformatics* 2019 (PMID `30768158`) | `RADIOLOGY_PATHOLOGY_COLLECTION` | `45` unique TCGA-BRCA diagnostic H&E ROIs + 22-class pathologist masks (`24` dev, `7` int, `14` unseen-hospital ext) | `e04b64ea4e922b0509d217d0a5bc8f9e8bd9661e55bc916cb7cc24a9367ea82b` | `CC0-1.0` |
| `CRC_VAL_HE_7K_MANNHEIM` | `nirschl-lab/kather_et_al_2018_val7k` (`@a404504`), Kather et al. *PLOS Med* 2019 (PMID `30677016`), NCT Heidelberg / Mannheim | `RADIOLOGY_PATHOLOGY_COLLECTION` | `1,436` real colorectal H&E patches (`0.50 um/px`, `0%` TCGA overlap) | `4dff7e81e52c9ebea5851190a32fdb983ea3b00f1ed40a0567b3f356423a9b2c` | `CC-BY-4.0` |
| `NCBI_TRIALGPT_ANNOTATIONS` | `ncbi/TrialGPT-Criterion-Annotations` (`@1cfcafd`), Jin et al. *Nat Commun* 2024 (NIH/NLM NCBI) | `MOLECULAR_GENOMIC_REFERENCE` | `1,015` 3-physician criterion labels (`105` SIGIR idealised patient-trial vignettes; `67` oncology rows) | `14c547184fac9b013cd17441fd028845b40150c76b022e58334f5494077e5234` | U.S. Gov Public Domain / `CC0` |
| `CTGOV_FROZEN_51_NCT` | `ClinicalTrials.gov` REST API v2 live snapshot | `MOLECULAR_GENOMIC_REFERENCE` | `51` full oncology & benchmark protocols with raw API SHA-256 digests | `ecbea240d9af1057d9d8b8b110a95db94ca375104b7acfaf8d6cf0772f7033f7` | NLM Public Domain |

