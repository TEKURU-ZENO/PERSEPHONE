# Cancer Typing v2: Design Fixed Before Testing

Written on 2026-11-05, before any expression data from the test cohorts was read. Only their clinical and sample tables, and the gene names in the PCAWG file, were looked at. `scripts/validate_cancer_typer.py` refuses to run if this file has changed since the model was locked.

## Question

Does a model trained across several cohorts, on within-sample ranks, type cancers better than the current router on cohorts neither has seen?

## Data used to build the model

- TCGA, all 33 cancers, in the GDC STAR pipeline (primary tumors, plus normals labelled by tissue, as in the current router).
- The five cohorts from the first external test: CPTAC-3, CPTAC-2, BEATAML1.0-COHORT, CGCI-HTMCP-CC, APOLLO-LUAD. They have already been used to test a model, so they are training data now and are never reported as a test.

## Choosing the model

All choices are made by leave-one-cohort-out on those five cohorts. The selection score is the mean per-cancer recall on their tumors.

| Choice | Options |
|---|---|
| Input | log2(TPM+1), or within-sample rank |
| Training data | TCGA only, or TCGA plus the other used cohorts |
| Principal components | 100 or 300 |
| Class weighting | none, or balanced, tried on the best of the above |

Fixed: logistic regression with C=0.1, the 5000 most variable genes in the training rows of each fit, genes from the current router that exist in both pipelines.

Correcting a test cohort using its own mean is not allowed, because a single new patient has no cohort.

## The uncertain output

The threshold is the lowest top probability at which the pooled leave-one-cohort-out accuracy among answered tumors reaches 90%. If that is never reached, the threshold giving the highest accuracy with at least 20% of tumors answered is used, and the report says so. It is fixed before testing.

## Test cohorts, untouched

Primary tumors are the main result. Metastases are reported separately. Labels come from these rules and nothing else.

| Cohort | Pipeline | Rule | Cancer |
|---|---|---|---|
| PCAWG LIRI-JP | ICGC, FPKM-UQ | primary tumors | LIHC |
| PCAWG OV-AU | ICGC, FPKM-UQ | primary tumors | OV |
| PCAWG PACA-AU | ICGC, FPKM-UQ | primary tumors | PAAD |
| PCAWG RECA-EU | ICGC, FPKM-UQ | primary tumors | KIRC |
| PCAWG ESAD-UK | ICGC, FPKM-UQ | primary tumors | ESCA |
| CMI-MBC | GDC STAR | site Breast, not "Not Reported" diagnosis | BRCA |
| CMI-MPC | GDC STAR | site Prostate gland | PRAD |
| WCDT-MCRPC | GDC STAR | all, metastatic | PRAD |
| NCICCR-DLBCL, CGCI-HTMCP-DLBCL, CTSP-DLBCL1 | GDC STAR | diagnosis contains "diffuse large B-cell" | DLBC |
| CDDP_EAGLE-1 | GDC STAR | site lung, adenocarcinoma diagnoses | LUAD |
| EXCEPTIONAL_RESPONDERS-ER | GDC STAR | colon adenocarcinoma, lung adenocarcinoma, glioblastoma, breast duct or lobular carcinoma, esophagus adenocarcinoma | COAD, LUAD, GBM, BRCA, ESCA |

PCAWG donors from US projects are left out because they are TCGA patients. Samples from cell lines or labelled normal are left out.

## Comparison

Both models score the same samples, once.

- **Primary result:** mean per-cancer recall on primary tumors, new minus current router, with a 95% bootstrap interval resampling samples within each cancer. The new model counts as better only if the interval excludes zero.
- **Also reported:** pooled accuracy, each cancer's recall, metastases, and how often the model answers and its accuracy when it does.
- **Known unfairness to the current router on PCAWG:** its conversion was built for STAR TPM, and PCAWG is FPKM-UQ. So PCAWG and GDC results are also shown separately.
- **Published comparison:** CUP-AI-Dx is context only. It used FFPE clinical samples and a different mix of cancers, and was not run on this data.

## What this cannot show

Most of the 33 cancers have no untouched test here. A single DLBC cohort is large, which is why the primary result is per-cancer. These are research data with known diagnoses, not cancers of unknown primary. No clinician reviews these results.

## Rules for the run

The test runs once. Any change made after seeing it makes that result no longer held out, and the report must say so.
