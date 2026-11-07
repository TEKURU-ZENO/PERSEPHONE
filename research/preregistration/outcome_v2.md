# Outcome Models v2: Design Fixed Before Testing

Written on 2026-11-05, before these models were trained or any survival data in the fresh cohorts was matched to expression. Only donor counts in the clinical table were looked at.

## Part 1: Survival

**Question.** Does a small gene signature add to age in cohorts it has not seen? Currently 1 of 8 external cohorts replicated any gain.

**Model.** One Cox model per cancer on overall survival, for cancers with at least 40 TCGA deaths, trained on TCGA in the GDC pipeline. Age plus the top genes by association with survival, chosen inside the training rows of each fit, with a ridge penalty on genes.

| Choice | Options |
|---|---|
| Input | log2(TPM+1), or within-sample rank |
| Genes | 20, 50 or 200 |
| Gene penalty | 10, 100 or 1000 |

**Selection.** Each option is scored on its gain in concordance over age alone, as the average of two things: TCGA held-out folds, and the used outside cohorts with at least 20 deaths (CPTAC-3, CGCI-HTMCP-CC, APOLLO-LUAD).

**Fresh test.** PCAWG donors with expression from LIRI-JP (LIHC), PACA-AU (PAAD), OV-AU (OV) and RECA-EU (KIRC). A cohort is scored only if it has at least 20 deaths. Time is survival time for deceased donors, and otherwise the later of survival time and last follow-up.

**Primary result.** Mean gain over age alone across scored cohorts, with a 95% bootstrap interval resampling donors within each cohort. The signature counts as adding value only if the interval excludes zero. A single cohort replicates only if its own interval excludes zero. The current genomic models are scored the same way for comparison.

**Limit stated in advance.** These cohorts have no consistent stage field, so this tests gain over age, not over stage. A signature could beat age only by standing in for stage. So a pass here is necessary but not sufficient for use.

## Part 2: The rule for retiring genomic risk

The app stops using a genomic risk model for a cancer unless a genomic model replicated in an outside test. Those cancers use the clinical model instead, and the app says so. Replication means the interval excludes zero in an outside cohort, as recorded in `external_validation_locked_v1_metrics.json` or in this test. Cancers with no outside test count as not replicated.

## Part 3: Relapse from Cycle 1

**This part is exploratory.** There is no untouched cohort, and the nadir and intensity floor results on these 85 patients have already been seen. No result here can count as a validation.

**Baseline.** Cycle 1 nadir PSA alone.

**Candidates, each with at most two features because there are only 19 relapses:** log nadir plus one of time to nadir, rate of PSA decline, or log baseline PSA.

**Method.** Leave-one-patient-out logistic regression on Cycle 1 data only. Each is compared with nadir alone by a paired bootstrap of AUROC. Also trained on Bruchovsky and tested on Shaw, and the reverse.

**Rule.** A candidate replaces nadir as the reference only if the paired interval excludes zero. If the intensity floor still does not beat nadir, the app stops showing the intensity index and its band as a risk score. The PSA floor, doubling time and forecast stay, because the forecast beat its baselines.

## Rules for the run

The survival test runs once. Any change made after seeing it means that result no longer counts as held out, and the report must say so. No clinician reviews these results.
