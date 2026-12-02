# Data sources, modelling approaches and plan

Written 2026-11-17. Every source below is marked with how far it was checked.

## 1. Datasets

### Downloaded, hash-checked and used

`scripts/fetch_open_datasets.py` downloads these and checks each file's SHA-256.

| Dataset | Cancer types | What is measured | Size | Used in |
|---|---|---|---|---|
| Canadian IAS trial (Bruchovsky et al.; Tanaka et al.) | Prostate | PSA and testosterone through intermittent androgen suppression cycles | 90 patients | `hybrid_ode.md`, `next_cycle.md` |
| Ghaffari Laleh et al. 2022, PLOS Comput Biol, S1 Data (CC BY 4.0) | NSCLC (four trials), bladder (one) | Longest diameter of one target lesion on CT, under atezolizumab or docetaxel | 1,472 patients; 819 with 5 or more scans | `tumor_size.md` |
| Gao et al. 2015, Nature Medicine, Supplementary Table 2 (publisher's terms) | Gastric, colorectal, breast, pancreatic, NSCLC, melanoma | Tumour volume in patient-derived xenografts under 62 treatments, plus RNA-seq, copy number and mutations | 277 models; 4,705 curves | `pdx.md` |
| GDSC2 release 8.4 (Sanger): fitted dose response, compounds, binary genetic features | Pan-cancer cell lines | LN_IC50 and AUC per drug and cell line; 270 gene mutations and copy-number regions | 286 drugs × 969 lines | `cellgemma.md` |
| DepMap 24Q4 (figshare 27993248): RSEM expected counts, model and profile tables | Pan-cancer cell lines | Bulk RNA-seq counts | 711 lines join to GDSC2 with mutation features | `cellgemma.md` |
| Tahoe-100M metadata (Hugging Face) | 50 cancer lines | SMILES and targets of the 379 drugs CellGemma was fine-tuned on | 379 drugs | `cellgemma.md` |
| MSigDB hallmarks 2023.2 (CC BY 4.0) | — | E2F targets and G2M checkpoint, the proliferation genes | 327 genes | `cellgemma.md` |
| CellGemma, `google/cellgemma-e4b` (Apache 2.0), revision `6212145e…` | Model | Predicted expression change of a cell under a drug | 15.4 GB weights, hashes checked | `cellgemma.md` |

- **Not in git:** the data files sit under `data/`, which git ignores. A fresh checkout gets them with the fetch script.
- **The PDX workbook:** it is the publisher's supplement, so it is downloaded rather than redistributed.

### Searched for, not publicly available

- **Zhang et al. 2017, adaptive abiraterone in prostate cancer:** no patient-level PSA series is deposited that I could find. The eLife 2022 follow-up describes 17 adaptive-therapy and 16 standard-of-care patients.

### Known, not checked in this session

Access terms and contents should be confirmed before any design is written against them.

| Source | What it offers | Access | Fit for PERSEPHONE |
|---|---|---|---|
| Project Data Sphere | Comparator arms of phase 3 trials, many with tumour measurements and PSA over time | Free registration | **High.** More longitudinal patient data, many cancers |
| Vivli, YODA, the CSDR successors | Full trial data, including the Roche trials behind the Laleh file | Proposal and approval | **High.** Covariates the public Laleh file lacks |
| MSK-CHORD (Jee et al., Nature 2024) on cBioPortal | Clinical, genomic and treatment timelines with outcomes; tens of thousands of patients | Open via cBioPortal | **High.** Genomics plus treatment plus time |
| AACR Project GENIE (BPC cohorts) | Curated clinical and genomic data with treatment and outcomes | Registration | **High** |
| TCGA / GDC | Genomics with clinical outcomes, 33 cancer types | Open tier | Medium. Survival, not trajectories |
| TCIA | Longitudinal imaging collections | Mostly open | Medium. Needs image processing |
| GDSC, CCLE / DepMap, PRISM, NCI-60, NCI ALMANAC | Cell-line drug response, including combinations | Open | Medium. Drug-response priors, not patient dynamics |
| PDCM Finder (formerly PDX Finder) | Catalogue of PDX and organoid models across providers | Open catalogue | Medium. Points to more PDX curves |
| SEER | Population incidence and survival | Registration | Low for forecasting; useful for baselines |
| CIViC, ClinVar, OncoKB | Variant interpretation | Open (OncoKB licensed) | Already used by the evidence pipeline |

## 2. Simulation and prediction approaches

| Approach | Status in PERSEPHONE | Tested result |
|---|---|---|
| Lotka–Volterra, sensitive against resistant | Built | PSA cycle 2: not better than a single exponential |
| Single exponential, last value | Built as baselines | Last value is the best tumour-size forecast in lung and bladder |
| Regression and growth (Stein) | Built (`tumor_size.py`) | Worse than last value in lung and bladder |
| Mixed effects, population priors (tM-GLV idea) | Built for LV and RG | Helps the mechanistic curve; alone, never beats the best baseline |
| Hybrid neural ODE (mechanism plus bounded learned correction) | Built for PSA and tumour size | Beats its own mechanistic base in all four tests; stacked, beats the simple baseline for PSA and PDX volume, not for lung and bladder lesions |
| Stacking with a baseline | Built | PSA cycle 3: better than a single exponential on mean error (18 of 31 patients) |
| Cell-response foundation model (CellGemma) | Built as an offline, cached, gated component (`cell_response/cellgemma.py`); multi-clone EGFR model built with no default kill rates (`simulation/egfr_clones.py`) | **Input check failed:** bulk RNA-seq input agreed with single-cell input below the model's own seed-to-seed noise (median r 0.37 against 0.51), so by the design the drug-sensitivity test was not run. CellGemma is restricted to single-cell references and kept out of the twin (`results/cellgemma.md`) |
| Treatment-aware correction (drug labels as inputs) | Built for PDX | Made forecasts worse (85 of 99 models); labels alone do not carry drug response |
| Gompertz, logistic, Bertalanffy | Not built | Laleh et al. report these fit well in-sample; forecasting is the open question |
| Tumour growth inhibition to survival (Claret-type) | Not built | Next step: link forecasts to outcomes |
| Agent-based (for example PhysiCell) | Not built | Simulation only; no data here to validate it |
| Temporal graph network | Not built | No dataset here has the graph structure it needs |
| Survival models (Cox, DeepSurv) | Not built | Needs MSK-CHORD or GENIE-type data |

## 3. Where the scientific gaps stand

| Gap | Before | Now |
|---|---|---|
| Second cohort for the temporal model | None | **Tested:** 1,472 lung and bladder patients. The recipe did not beat the last value there (`tumor_size.md`). |
| More cancer types | Prostate only | Prostate, NSCLC, bladder; and gastric, colorectal, breast, pancreatic, NSCLC, melanoma in xenografts. Better than the last value in all six xenograft types (`pdx.md`). |
| Treatment as a model input | None | **Tested (PDX):** drug labels made forecasts worse. Next: drug-response priors (CellGemma test, `cellgemma.md`). |
| Transfer to unseen trials or cancer types | Untested | **Tested:** no transfer to an unseen trial (lung and bladder); to an unseen cancer type (PDX), better for breast, worse for pancreatic, no difference shown for four. |
| Date checks only in cycles 1 and 2 | Open | **Fixed:** every cycle is checked. Same two patients; no earlier result changes. |
| Measurements beyond PSA or diameter | Open | Still open: needs ctDNA, imaging or genomics linked to time (MSK-CHORD, GENIE, Project Data Sphere) |
| Link to treatment benefit | Open | Still open: needs outcome data |
| Clinician review of safety rules | Open | Still needs a person |

## 4. Plan

1. **Done: the PDX test** (`research/results/pdx.md`).
1a. **Done: CellGemma** (`research/results/cellgemma.md`). Bulk input was rejected, so the sensitivity test was not run. Next, if pursued: the same question on Tahoe-100M's 50 lines with their own single-cell profiles, for drugs outside Tahoe.
2. **Project Data Sphere comparator arms:** register, pick trials with tumour measurements, and write a design in advance. This is the cheapest source of more real-patient trajectories.
3. **MSK-CHORD:** a treatment-timeline model with genomics. Ask whether mutations plus treatment history predict time to next treatment better than treatment history alone.
4. **Genomics in the PDX correction:** the same file has RNA-seq and mutations for the same models. Ask whether adding them to the drug labels improves forecasts. This needs a new design, written in advance, and new held-out models or a new endpoint, because the PDX test models will have been seen.
5. **Link forecasts to outcome:** a growth-inhibition-to-survival model on any cohort with both.
6. **Not planned until there is suitable data:** a temporal graph network, and calibrating an agent-based simulator.

## 5. Rules carried forward

- **Design first:** each test has a design written and hashed before it runs.
- **Run once:** each test runs once, records a ledger entry, and refuses to run again.
- **No removals:** earlier claims are not removed or rewritten when a later test disagrees. The later result is added beside them.
- **No invented data:** missing data stays missing and is counted.
