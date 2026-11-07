# Tumor vs Normal v2: Design Fixed Before Testing

Written on 2026-11-05, before these models were trained or any normal sample in the fresh test cohorts was read.

## Question

The current models rank tumors above normals well, but their thresholds do not carry over: only 1 of 5 cancers met the criteria on outside data. Do models trained directly on the GDC pipeline, with thresholds calibrated on outside data, make more correct calls on data they have not seen?

**Disclosed before testing:** the tumor samples of PCAWG RECA-EU and LIRI-JP were scored by the cancer typing model in step 3, and that test showed plain log values doing poorly on PCAWG. That is why ranks are an option here. No tissue model has seen these cohorts, and the normal samples have not been read.

## Models compared

- **Current:** the existing specialist for each cancer, with its pipeline conversion and locked thresholds.
- **New:** one model per cancer, trained on TCGA in the GDC pipeline, for the 16 cancers with at least 10 TCGA normals. Logistic regression on 30 principal components, the same model form as the current one.

## Choosing the model

| Choice | Options |
|---|---|
| Input | log2(TPM+1), or within-sample rank |
| Target rate for the two thresholds | 99%, 95% or 90% |

Selection data, used with thresholds taken from within training only:

1. TCGA patients held out from training (20% by a hash of the patient), measured in the older RSEM pipeline. This stands in for a change of pipeline without using any test cohort.
2. CPTAC-3's calibration half, for HNSC, KIRC, LUAD, LUSC and UCEC.

The score is the mean, across every cancer and dataset, of the balanced call rate: the average of tumors called tumor and normals called normal. An indeterminate call counts as not correct.

## Calibration

CPTAC-3 samples are split in half by a hash of the patient. For cancers with at least 10 normals and 10 tumors in the calibration half, the final thresholds come from that half, at the chosen rate. Other cancers keep their training thresholds. Thresholds are never set using a sample they are later scored on.

## Tests

The main result needs both tumors and normals from cohorts no tissue model has seen. Only two exist here.

| Set | Cohorts | Role |
|---|---|---|
| **Fresh** | PCAWG RECA-EU (KIRC), PCAWG LIRI-JP (LIHC): primary tumors, and normals labelled solid tissue or adjacent | **Primary result** |
| Held-out half | CPTAC-3's other half: HNSC, KIRC, LUAD, LUSC, UCEC | Secondary. These patients were scored by the current model in the first external test, so this is not a fresh cohort |
| Tumors only | CMI-MBC (BRCA), CMI-MPC (PRAD), CDDP_EAGLE-1 (LUAD) | Secondary. Shows tumors called tumor, but says nothing about normals |

**Primary result:** mean balanced call rate on the fresh set, new minus current, with a 95% bootstrap interval resampling samples within each cohort and tissue type. The new model counts as better only if the interval excludes zero.

**Also reported, with the criteria unchanged:** AUROC at least 0.95, at least 90% of tumors called tumor, at least 90% of normals called normal, per cancer.

## What this cannot show

The primary result rests on two cancers and one pipeline, because few outside cohorts include normal tissue. Adjacent normal tissue is not the same as healthy tissue, and these results say nothing about telling cancer from benign disease. The 17 cancers without enough normals get no new model. No clinician reviews these results.

## Rules for the run

The test runs once. Any change made after seeing it means that result no longer counts as held out, and the report must say so.
