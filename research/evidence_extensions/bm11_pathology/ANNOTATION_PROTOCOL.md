# BM-11 Digital Pathology Image Annotation & Provenance Protocol

## 1. Source Collections & Licensing

1. **BCSS — Breast Cancer Semantic Segmentation (`Amgad et al., Bioinformatics 35(18):3461–3467, 2019`)**
   - **Upstream Origin:** Diagnostic FFPE H&E whole-slide images from The Cancer Genome Atlas Breast Invasive Carcinoma (`TCGA-BRCA`, NCI Genomic Data Commons) annotated via the Digital Slide Archive (`HistomicsTK`) structured pathologist + medical-observer crowdsourcing protocol supervised and verified by senior breast pathologists.
   - **Mirror & Hash Lock:** `https://huggingface.co/datasets/nabil-m/bcss` (`CC0 1.0` Public Domain Dedication). Every downloaded RGB ROI (`rgbs_colorNormalized/*.png`) and pixel mask (`masks/*.png`) is verified against its Git-LFS SHA-256 digest and recorded in `image_dataset_manifest.json`.
   - **Physical Resolution:** Standardized to `0.2500 µm/px` (`40×` Aperio ScanScope equivalent) with Reinhard stain normalization from upstream release.
   - **Pixel Label Ontology (`meta/gtruth_codes.tsv`):**
     - `0`: `outside_roi` (unannotated slide border — excluded from training and scoring, weight `0`)
     - `1`: `tumor` (invasive breast carcinoma epithelium)
     - `2`: `stroma` (cancer-associated desmoplastic/fibrous stroma)
     - `3`: `lymphocytic_infiltrate` (tumour-infiltrating lymphocytes)
     - `4`: `necrosis_or_debris`
     - `5..6, 8..14, 16..18, 21`: benign acini/ducts (`13`), adipose (`9`), blood vessels (`18`), plasma cells (`10`), nerves (`16`), etc.
     - `7`: `exclude` and `15`: `undetermined` (ambiguous artefact regions marked by reviewing pathologists — excluded from scoring)
     - `19`: `angioinvasion` and `20`: `dcis` (intravascular / in-situ neoplastic epithelium)

2. **CRC-VAL-HE-7K — External Non-TCGA Colorectal Histopathology (`Kather et al., PLOS Medicine 16(1):e1002730, 2019`)**
   - **Upstream Origin:** Independent external validation cohort from **Pathology Archive Mannheim, University Medical Center Mannheim, Heidelberg University, Germany** (`50` colorectal adenocarcinoma patients, completely disjoint from NCT Biobank Heidelberg training set and `0%` overlap with TCGA).
   - **Mirror & Hash Lock:** `https://huggingface.co/datasets/nirschl-lab/kather_et_al_2018_val7k` (`test` Arrow shard `SHA-256: 4dff7e81e52c9ebea5851190a32fdb983ea3b00f1ed40a0567b3f356423a9b2c`, License: `CC BY 4.0`).
   - **Physical Resolution:** `224 × 224` pixels at `0.50 µm/px` (`20×` Aperio scanner), unnormalized native hospital H&E staining (testing cross-scanner and unnormalized stain shift).
   - **Expert Pathologist Labels:** `0: ADI` (adipose), `1: BACK` (background glass), `2: DEB` (debris), `3: LYM` (lymphocytes), `4: MUC` (mucus), `5: MUS` (smooth muscle), `6: NORM` (normal colon mucosa), `7: STR` (cancer-associated stroma), `8: TUM` (colorectal adenocarcinoma epithelium).

## 2. Patient-Level & Hospital-Level Separation Rules

- **Patient Identifier Extraction:** Every TCGA slide filename `TCGA-<TSS>-<Participant>-DX1_...` maps deterministically to `patient_id = TCGA-<TSS>-<Participant>` and `institution_tss = <TSS>`.
- **Zero Patient Overlap:** Verified programmatically (`set(dev_patients) & set(val_patients) == set()` and `set(dev_patients) & set(ext_patients) == set()`).
- **Zero Hospital Overlap for External-Site Split:** Held-out external hospitals `OL, LL, E2, EW, GM, S3` share **zero** institution codes with the development hospitals.
- **Zero TCGA Overlap for Cross-Scanner Mannheim Cohort:** `CRC-VAL-HE-7K` originates from Mannheim, Germany (`0.50 µm/px` unnormalized colorectal H&E), sharing zero patients, scanners, institutions, or organ sites with TCGA-BRCA.
