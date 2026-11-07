# Tumor vs Normal v2: Test

- **Run (UTC):** `2026-11-05T16:22:48.334858+00:00`
- **Runs of this test so far:** 1
- **Model:** rank input, thresholds at a 90% target rate
- **Design, fixed before testing:** `research/preregistration/tumor_normal_v2.md`

> Research use only. Adjacent normal tissue is not healthy tissue, and this says nothing about telling cancer from benign disease. No clinician reviewed these results.

## Primary result

Fresh cohorts, two cancers. Difference in mean balanced call rate, new minus current: **+23.6 points** (95% CI +21.5 to +25.0). The new models are better by the fixed rule.

| Cancer | Tumors / normals | Tumors called tumor, new | Current | Normals called normal, new | Current | New AUROC | New met criteria | Current met criteria |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| KIRC (PCAWG RECA-EU) | 64 / 36 | 100.0% | 100.0% | 94.4% | 0.0% | 1.000 | Yes | No |
| LIHC (PCAWG LIRI-JP) | 68 / 62 | 95.6% | 95.6% | 95.2% | 95.2% | 0.986 | Yes | Yes |

## CPTAC-3 held-out half

These patients were scored by the current model in the first external test, so this is not a fresh cohort.

| Cancer | Tumors / normals | Tumors called tumor, new | Current | Normals called normal, new | Current | New AUROC | New met criteria | Current met criteria |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| HNSC | 111 / 37 | 97.3% | 96.4% | 97.3% | 91.9% | 0.979 | Yes | Yes |
| KIRC | 161 / 71 | 99.4% | 56.5% | 100.0% | 100.0% | 1.000 | Yes | No |
| LUAD | 148 / 125 | 100.0% | 100.0% | 95.2% | 68.0% | 0.999 | Yes | No |
| LUSC | 57 / 45 | 100.0% | 100.0% | 100.0% | 100.0% | 1.000 | Yes | Yes |
| UCEC | 245 / 27 | 95.1% | 99.2% | 88.9% | 74.1% | 0.972 | No | No |

## Tumors only

These cohorts have no normal samples, so they say nothing about false tumor calls.

| Cancer | Tumors / normals | Tumors called tumor, new | Current | Normals called normal, new | Current | New AUROC | New met criteria | Current met criteria |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| BRCA (CMI-MBC) | 136 / 0 | 60.3% | 54.4% | - | - | - | - | - |
| PRAD (CMI-MPC) | 38 / 0 | 94.7% | 65.8% | - | - | - | - | - |
| LUAD (CDDP_EAGLE-1) | 48 / 0 | 100.0% | 100.0% | - | - | - | - | - |

## Where thresholds came from

- BLCA: TCGA, within training
- BRCA: TCGA, within training
- COAD: TCGA, within training
- ESCA: TCGA, within training
- HNSC: CPTAC-3 calibration half
- KICH: TCGA, within training
- KIRC: CPTAC-3 calibration half
- KIRP: TCGA, within training
- LIHC: TCGA, within training
- LUAD: CPTAC-3 calibration half
- LUSC: CPTAC-3 calibration half
- PRAD: TCGA, within training
- READ: TCGA, within training
- STAD: TCGA, within training
- THCA: TCGA, within training
- UCEC: CPTAC-3 calibration half

## What this does not show

The primary result rests on two cancers and one pipeline, because few outside cohorts include normal tissue. Cancers without enough TCGA normals have no new model.
