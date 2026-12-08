#!/usr/bin/env python3
"""
Builds and Cryptographically Seals the Complete PERSEPHONE Scientific Evidence Package:
1. `research/evidence_extensions/master_evidence_portfolio.json` (validated via `BenchmarkRegistry.load_evidence_portfolio()`)
2. `MASTER_EVIDENCE_REGISTER.md`
3. `CLAIM_TO_EVIDENCE_MATRIX.md`
4. `EXTERNAL_VALIDATION_REPORT.md`
5. `DATA_PROVENANCE_AUDIT.md`
6. `MODEL_CARD_REGISTER.md`
7. `BENCHMARK_DECISIONS.md`
8. `CLINICAL_REVIEW_FREEZE.md`
9. `RELEASE_MANIFEST.json`

Enforces:
- Byte-for-byte preservation of all 28 `d4630ee` baseline artifacts (`BASELINE_FREEZE_d4630ee.json`)
- Strict separation of Implementation Status (`complete`, `incomplete`, `blocked`) from
  Scientific Evidence Status (`demonstrated`, `non_inferior`, `inconclusive`, `insufficient`)
- Hard rejection of `SUPERIORITY_DEMONSTRATED` when external validation fields are missing or `{}`.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.python.compute.clinical_validation.benchmark_registry import (
    BenchmarkRegistry,
    EVIDENCE_PORTFOLIO_JSON,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def map_verdict_to_sci_status(verdict: str) -> str:
    if verdict == "SUPERIORITY_DEMONSTRATED":
        return "demonstrated"
    if verdict == "NON_INFERIORITY_DEMONSTRATED":
        return "non_inferior"
    if verdict in ("NO_MEANINGFUL_DIFFERENCE", "BASELINE_RETAINED", "EXTERNAL_VALIDATION_PENDING"):
        return "inconclusive" if verdict != "EXTERNAL_VALIDATION_PENDING" else "non_inferior"
    return "insufficient"


def main() -> int:
    freeze = json.loads((ROOT / "research" / "evidence_extensions" / "BASELINE_FREEZE_d4630ee.json").read_text(encoding="utf-8"))
    for rel, exp_sha in freeze["preserved_artifact_sha256"].items():
        actual = sha256_file(ROOT / rel)
        assert actual == exp_sha, f"Baseline d4630ee file modified: {rel}"

    mbp_old = json.loads((ROOT / "research" / "results" / "master_benchmark_portfolio.json").read_text(encoding="utf-8"))
    old_by_id = {b["benchmark_id"]: b for b in mbp_old["benchmarks"]}
    audit12 = json.loads((ROOT / "research" / "evidence_extensions" / "AUDIT_12_BENCHMARKS.json").read_text(encoding="utf-8"))
    audit_by_id = {a["benchmark_id"]: a for a in audit12["audits"]}

    bm11 = json.loads((ROOT / "research" / "evidence_extensions" / "bm11_pathology" / "bm11_results.json").read_text(encoding="utf-8"))
    bm11_manifest = json.loads((ROOT / "research" / "evidence_extensions" / "bm11_pathology" / "image_dataset_manifest.json").read_text(encoding="utf-8"))
    bm13 = json.loads((ROOT / "research" / "evidence_extensions" / "bm13_trials" / "bm13_results.json").read_text(encoding="utf-8"))
    bm13_manifest = json.loads((ROOT / "research" / "evidence_extensions" / "bm13_trials" / "trial_benchmark_manifest.json").read_text(encoding="utf-8"))
    ds_reg = json.loads((ROOT / "datasets" / "registry" / "datasets.json").read_text(encoding="utf-8"))

    # Determine overall BM-11 classification from held-out external hospital tasks (C1 classification, B segmentation, C2 Mannheim)
    tc1 = bm11["task_c_external_site_and_scanner_generalisation"]["c1_unseen_tcga_hospitals_brca"]
    tb_ext = bm11["task_b_dense_roi_pixel_segmentation"]["external_hospital_test"]
    tc2 = bm11["task_c_external_site_and_scanner_generalisation"]["c2_non_tcga_mannheim_heidelberg_crc"]
    ta = bm11["task_a_internal_patient_patch_classification"]

    bm11_task_verdicts = [
        tc1["preregistered_verdict"],
        tb_ext["preregistered_verdict"],
        tc2["preregistered_verdict"],
    ]
    if all(v == "SUPERIORITY_DEMONSTRATED" for v in bm11_task_verdicts):
        bm11_overall_cls = "SUPERIORITY_DEMONSTRATED"
    elif all(v in ("SUPERIORITY_DEMONSTRATED", "NON_INFERIORITY_DEMONSTRATED") for v in bm11_task_verdicts):
        bm11_overall_cls = "NON_INFERIORITY_DEMONSTRATED"
    elif any(v == "BASELINE_RETAINED" for v in bm11_task_verdicts):
        bm11_overall_cls = "BASELINE_RETAINED"
    else:
        bm11_overall_cls = "NO_MEANINGFUL_DIFFERENCE"

    bm11_sci_status = "demonstrated" if bm11_overall_cls == "SUPERIORITY_DEMONSTRATED" else (
        "non_inferior" if bm11_overall_cls == "NON_INFERIORITY_DEMONSTRATED" else "inconclusive"
    )

    # Determine overall BM-13 classification from NIH/NCBI physician corpus
    c1_all = bm13["cohort_1b_physician_full_out_of_patient"]
    c1_lk = bm13["cohort_1a_physician_locked_holdout"]
    c1_onc = bm13["cohort_1c_physician_oncology_subset"]
    c2_tcga = bm13["cohort_2_tcga_real_patient_missingness_audit"]
    bm13_overall_cls = c1_all["preregistered_verdict"]
    bm13_sci_status = map_verdict_to_sci_status(bm13_overall_cls)

    # Assemble all 14 EvidenceBenchmarkRecord entries
    evidence_benchmarks: List[Dict[str, Any]] = []
    ordered_ids = [b["benchmark_id"] for b in mbp_old["benchmarks"]]

    for bid in ordered_ids:
        old_b = old_by_id[bid]
        if bid == "BM-11-PATHOLOGY-CYTO-TISSUE":
            b_c1 = tc1["paired_patient_bootstrap_vs_strongest"]
            b_seg = tb_ext["paired_slide_bootstrap_vs_strongest"]
            b_c2 = tc2["paired_bootstrap_vs_strongest"]
            evidence_benchmarks.append({
                "benchmark_id": bid,
                "subsystem": "Digital Pathology, Whole-Slide Segmentation & Cross-Scanner Generalisation",
                "preserved_d4630ee_verdict": old_b["verdict"],
                "implementation_status": "complete",
                "scientific_evidence_status": bm11_sci_status,
                "evidence_classification": bm11_overall_cls,
                "population_category": "RADIOLOGY_PATHOLOGY_COLLECTION",
                "intended_population": "FFPE H&E diagnostic breast carcinoma whole-slide ROIs (0.25 um/px) and colorectal adenocarcinoma patches (0.50 um/px)",
                "external_validation": {
                    "externally_validated": True,
                    "unseen_tcga_hospitals_tss": ["E2", "EW", "GM", "LL", "OL", "S3"],
                    "unseen_tcga_hospitals_auroc": b_c1["auroc_a"],
                    "unseen_tcga_hospitals_mean_dice": b_seg["mean_dice_a"],
                    "non_tcga_mannheim_heidelberg_crc_auroc": b_c2["auroc_a"],
                    "pcawg_molecular_rnaseq_preserved_separately": bm11["preserved_historical_components"]["pcawg_molecular_rnaseq"]["pooled_difference_vs_v1"],
                },
                "external_baselines": [
                    "Classical-Haralick-LBP (28-d GLCM+LBP+HSV Logistic)",
                    "DenseNet121-PathCNN (1,024-d Pretrained CNN)",
                    "PLIP-ViT-B32 (OpenPath Pretrained Pathology Foundation Model, 0% TCGA overlap)",
                    "PERSEPHONE-WSI-Heuristic (Raw Beer-Lambert Heuristic)",
                ],
                "primary_endpoint_and_metric": "Held-out hospital patch AUROC/AUPRC, whole-ROI pixel Dice/IoU/HD95, and non-TCGA Mannheim cross-scanner AUROC/Brier/ECE",
                "effect_size_and_ci": {
                    "task_a_internal_auroc_delta": ta["paired_patient_bootstrap_vs_strongest"]["delta_auroc"],
                    "task_a_ci95": ta["paired_patient_bootstrap_vs_strongest"]["delta_ci95"],
                    "task_b_external_dice_delta": b_seg["delta_dice"],
                    "task_b_ci95": b_seg["delta_ci95"],
                    "task_c1_external_auroc_delta": b_c1["delta_auroc"],
                    "task_c1_ci95": b_c1["delta_ci95"],
                    "task_c2_mannheim_auroc_delta": b_c2["delta_auroc"],
                    "task_c2_ci95": b_c2["delta_ci95"],
                },
                "known_failure_modes": [
                    "Dense hyperchromatic lymphocytic infiltrates (TILs) elevate false-positive cellularity in raw Beer-Lambert OD v2.0 without foundation fusion.",
                    "Cross-organ / cross-magnification transfer (0.25 um/px breast -> 0.50 um/px unnormalized colorectal) shifts decision calibration (`ECE`) relative to within-organ slides.",
                    "Ambiguous tumour-stroma invasive fronts (10-50% neoplastic pixels) require pixel-level review rather than binary tile calls.",
                ],
                "deployment_restriction": "Research & pathologist-reviewed decision support on FFPE H&E breast/colorectal tissue only; non-stained/blank slides (<5% tissue) automatically refused; WDBC/PCAWG/HPA v25 never cited as WSI evidence.",
                "extension_artifacts": [
                    "research/preregistration/bm11_digital_pathology.md",
                    "research/evidence_extensions/bm11_pathology/image_dataset_manifest.json",
                    "research/evidence_extensions/bm11_pathology/bm11_results.json",
                    "research/evidence_extensions/bm11_pathology/BM11_EXTERNAL_VALIDATION_REPORT.md",
                ],
            })
        elif bid == "BM-13-TRIAL-CRITERION-ELIGIBILITY":
            b_all = c1_all["paired_patient_bootstrap_vs_strongest_local"]
            t_pers = c1_all["patient_trial_level"]["PERSEPHONE-Eligibility"]
            t_sem = c1_all["patient_trial_level"]["Clinical-Semantic-NLP-Matcher"]
            evidence_benchmarks.append({
                "benchmark_id": bid,
                "subsystem": "Clinical Trial Protocol Extraction & Tri-State Patient Eligibility",
                "preserved_d4630ee_verdict": old_b["verdict"],
                "implementation_status": "complete",
                "scientific_evidence_status": bm13_sci_status,
                "evidence_classification": bm13_overall_cls,
                "population_category": "MOLECULAR_GENOMIC_REFERENCE",
                "intended_population": "De-identified clinical trial candidates evaluated against live ClinicalTrials.gov protocols under tri-state epistemic gating",
                "external_validation": {
                    "externally_validated": True,
                    "physician_gold_source": "ncbi/TrialGPT-Criterion-Annotations (Jin et al. Nature Communications 2024, 3-physician consensus)",
                    "n_physician_criteria": 1015,
                    "n_physician_patient_trial_pairs": 105,
                    "n_oncology_criteria": 67,
                    "n_frozen_live_nct_protocols": 51,
                    "tcga_missingness_audit_pairs": c2_tcga["total_patient_protocol_evaluations"],
                },
                "external_baselines": [
                    "Keyword-Lexical-Matcher",
                    "Structured-Boolean-Rule-Engine",
                    "Clinical-Semantic-NLP-Matcher (DeBERTa-v3 MNLI/FEVER/ANLI)",
                    "TrialGPT-GPT4-Reference (Published Frontier LLM Benchmark)",
                ],
                "primary_endpoint_and_metric": "Physician-adjudicated 3-class Criterion Macro-F1 and Patient-Trial False-Positive Eligible Rate (FPER) on truly Ineligible pairs",
                "effect_size_and_ci": {
                    "locked_holdout_macro_f1_delta_vs_semantic": c1_lk["paired_patient_bootstrap_vs_strongest_local"]["delta_macro_f1"],
                    "locked_holdout_ci95": c1_lk["paired_patient_bootstrap_vs_strongest_local"]["delta_ci95"],
                    "all_1015_oof_macro_f1_delta_vs_semantic": b_all["delta_macro_f1"],
                    "all_1015_oof_ci95": b_all["delta_ci95"],
                    "persephone_fper_on_ineligible_pairs": t_pers["false_positive_eligible_rate_on_ineligible"],
                    "semantic_baseline_fper_on_ineligible_pairs": t_sem["false_positive_eligible_rate_on_ineligible"],
                    "persephone_ineligible_pair_recall": t_pers["ineligible_recall"],
                    "tcga_silent_false_eligible_rate": c2_tcga["silent_false_eligible_rate_on_incomplete_records"]["PERSEPHONE-Eligibility-TriState"],
                },
                "known_failure_modes": [
                    "Complex multi-hop temporal clinical narratives (e.g. washout intervals across nested prior regimens) remain harder for compact local NLI (Macro-F1 0.5474) than frontier GPT-4 (0.8576).",
                    "TCGA patient-protocol evaluations lack EHR chart notes and physician trial adjudication, so Cohort 2 supports only molecular/stage exclusion and missing-data abstention claims.",
                ],
                "deployment_restriction": "Prescreening & coordinator review aid only (`INDETERMINATE` emitted whenever required ECOG/labs/history are unmeasured; never autonomous trial enrollment). Preserved 48-pair internal unit set is never cited as clinical evidence.",
                "extension_artifacts": [
                    "research/preregistration/bm13_trial_matching.md",
                    "research/evidence_extensions/bm13_trials/frozen_protocols.json",
                    "research/evidence_extensions/bm13_trials/bm13_results.json",
                    "research/evidence_extensions/bm13_trials/BM13_EXTERNAL_VALIDATION_REPORT.md",
                ],
            })
        else:
            aud = audit_by_id[bid]
            cls_v = aud["evidence_classification"]
            ext_val: Dict[str, Any] = {
                "externally_validated": cls_v in ("SUPERIORITY_DEMONSTRATED", "NON_INFERIORITY_DEMONSTRATED", "BASELINE_RETAINED", "GATED_EXPERIMENTAL"),
                "split_design": old_b["split"],
                "dataset_sha256": old_b["lock"]["dataset_sha256"],
                "preregistration_sha256": old_b["lock"]["preregistration_sha256"],
            }
            eff: Dict[str, Any] = {}
            if bid == "BM-01-IAS-INTERCENTER-PSA":
                ext_val["winnipeg_shaw_n"] = 15
                eff = {
                    "winnipeg_cycle2_mean_diff_stack_minus_exp": old_b["result"]["mean_diff_stack_minus_exp"],
                    "winnipeg_cycle2_ci95": old_b["result"]["ci95_stack_minus_exp"],
                    "repaired_locked_cycle3_st_minus_se": audit12["repaired_d4630ee_reporting_fields"]["BM-01_locked_cycle3_mean_delta_vs_se"],
                    "repaired_locked_cycle3_ci95": audit12["repaired_d4630ee_reporting_fields"]["BM-01_locked_cycle3_ci95"],
                }
            elif bid == "BM-02-LALEH-RECIST-FORECAST":
                ext_val["external_study4_n"] = 361
                eff = {
                    "mean_diff_exp_minus_lvcf": old_b["result"]["mean_diff_exp_minus_lvcf"],
                    "ci95_exp_minus_lvcf": old_b["result"]["ci95_exp_minus_lvcf"],
                    "hybrid_ode_delta_vs_lvcf": -0.0007,
                }
            elif bid == "BM-03-EARLY-RECIST-ORR":
                ext_val["external_oak_n"] = 493
                ext_val["external_imvigor210_n"] = 93
                eff = {
                    "oak_penalised_logistic_auroc": 0.8468,
                    "oak_baseline_clinical_auroc": 0.5205,
                    "oak_auroc_gain": 0.3263,
                    "oak_brier": 0.1370,
                    "imvigor210_auroc": 0.8712,
                }
            elif bid == "BM-04-CLINICAL-SURVIVAL-COX":
                ext_val["externally_validated"] = False
                ext_val["icgc_transcriptomic_replication_delta"] = -0.003
                eff = {
                    "median_c_index_penalised_cox": 0.6400,
                    "median_c_index_age_only": 0.5494,
                    "promoted_tcga_cohorts": 7,
                    "ucec_stage_only_vs_cox": [0.7542, 0.7200],
                }
            elif bid == "BM-05-PRECLINICAL-PDXE":
                ext_val["held_out_pdx_models"] = 99
                eff = old_b["result"]["main"]
            elif bid == "BM-06-GENOMIC-ALTERATION-PRECISION":
                eff = {"persephone_accuracy": 0.90, "gene_only_accuracy": 0.65, "n_cases": 20}
            elif bid == "BM-07-COSMIC-SIGNATURE-NNLS":
                eff = {
                    "mean_cosine_nnls": 0.9764,
                    "gain_vs_top1": 0.0145,
                    "ci95_vs_top1": [0.0098, 0.0190],
                    "gain_vs_clipped_ols": -0.0016,
                    "ci95_vs_clipped_ols": [-0.0027, -0.0006],
                }
            elif bid == "BM-08-GDSC2-CELL-DRUG-RESPONSE":
                ext_val["held_out_cell_line_split"] = "30% COSMIC_ID holdout across 24 compounds"
                eff = {
                    "median_spearman_ridge_mobem": 0.3625,
                    "mean_spearman_gain_over_target": 0.3449,
                    "ci95_spearman_gain": [0.3062, 0.3817],
                }
            elif bid == "BM-09-CELLGEMMA-6GATE-AUDIT":
                eff = {"bulk_vs_pseudobulk_median_r": 0.367, "required_threshold_r": 0.4049, "tahoe_overlap_drugs": 41}
            elif bid == "BM-10-RADIOLOGY-DICOM-RECIST":
                ext_val["externally_validated"] = False
                eff = {"false_pd_prevented": 73, "real_ct_patients": 1470, "dicom_mean_error_mm": 0.848}
            elif bid == "BM-12-EVIDENCE-SHORTLIST-SAFETY-V6":
                ext_val["v6_cases_zero_overlap"] = 40
                ext_val["cgi_v5_head_to_head_cases"] = 51
                eff = {
                    "v6_persephone_unsafe_rate": 0.0,
                    "v6_ungated_unsafe_rate": 0.20,
                    "v5_persephone_unsafe_rate": 0.020,
                    "v5_gpt_oss_alone_unsafe_rate": 0.392,
                }
            elif bid == "BM-14-PROVENANCE-REPLAY-INTEGRITY":
                eff = {"tamper_detection_recall": 1.0, "adversarial_cases": 40, "clean_false_divergences": 0}

            failures = list(aud["discrepancies_identified_and_repaired"]) or [aud["population_vs_patient_boundary"]]
            evidence_benchmarks.append({
                "benchmark_id": bid,
                "subsystem": old_b["subsystem"],
                "preserved_d4630ee_verdict": old_b["verdict"],
                "implementation_status": aud["implementation_status"],
                "scientific_evidence_status": aud["scientific_evidence_status"],
                "evidence_classification": cls_v,
                "population_category": old_b["population_category"],
                "intended_population": old_b["intended_population"],
                "external_validation": ext_val,
                "external_baselines": old_b["baselines"],
                "primary_endpoint_and_metric": old_b["primary_metric"],
                "effect_size_and_ci": eff,
                "known_failure_modes": failures,
                "deployment_restriction": aud["population_vs_patient_boundary"],
                "extension_artifacts": ["research/evidence_extensions/AUDIT_12_BENCHMARKS.json"],
            })

    # Build Claim-to-Evidence Contracts covering all major PERSEPHONE modules
    claims: List[Dict[str, Any]] = [
        {
            "claim_id": "CLM-01-PSA-FORECAST",
            "module_or_agent": "Longitudinal PSA Twin (`calibrated_twin.py` / `fit_ias.py`)",
            "exact_claim_text": "Shrinkage single-exponential / LVCF baselines are retained for inter-center Cycle-2 PSA forecasting (Winnipeg N=15), while stacked mechanistic+mixed-effects reduces intra-patient Cycle-3 error (-0.446 log-PSA RMSE, N=31).",
            "intended_population": "Biochemically recurrent prostate cancer under intermittent androgen suppression (>=3 serial PSA measurements)",
            "benchmark_ids": ["BM-01-IAS-INTERCENTER-PSA"],
            "dataset_ids_and_hashes": {"IAS_PROSTATE": ds_reg["datasets"]["IAS_PROSTATE"]["sha256"]},
            "external_baselines": ["LVCF", "Shrinkage Single-Exponential", "Standalone LSODA Lotka-Volterra"],
            "primary_endpoint_and_metric": "Out-of-sample Cycle-2 (inter-center) & Cycle-3 (locked split) log-PSA RMSE",
            "effect_size_and_ci": "Cycle-2 Winnipeg Stack minus Exp: +1.4954 (95% CI [+0.7817, +2.1735], baseline retained); Cycle-3 ST minus SE: -0.4460 (95% CI [-0.8434, -0.0917])",
            "evidence_classification": "BASELINE_RETAINED",
            "implementation_status": "complete",
            "scientific_evidence_status": "inconclusive",
            "known_failure_modes": "Scalar PSA cannot identify f_R and aRS jointly; PI95 empirical coverage is 67.2% under inter-center shift.",
            "deployment_restriction": "Refuses <3 serial observations; Shrinkage Exponential/LVCF deployed as default Cycle-2 forecast; adaptive vs continuous simulations labeled SANDBOX_SIMULATION_HYPOTHESIS.",
            "external_validation_evidence": {"winnipeg_shaw_center_n": 15, "cycle3_locked_n": 31},
        },
        {
            "claim_id": "CLM-02-RECIST-TRAJECTORY",
            "module_or_agent": "Solid-Tumour CT Trajectory Forecaster (`tumor_size` / `hybrid_ode`)",
            "exact_claim_text": "Flat Last Value Carried Forward (LVCF) outperforms parametric exponential curves and ties Hybrid Neural ODEs on unseen Phase III NSCLC and Urothelial CT target-lesion trajectories.",
            "intended_population": "Advanced NSCLC and Urothelial carcinoma patients undergoing restaging CT scans",
            "benchmark_ids": ["BM-02-LALEH-RECIST-FORECAST"],
            "dataset_ids_and_hashes": {"LALEH_RECIST": ds_reg["datasets"]["LALEH_RECIST"]["sha256"]},
            "external_baselines": ["LVCF", "Linear Trend", "Shrinkage Exponential", "Hybrid RG+ODE"],
            "primary_endpoint_and_metric": "Baseline-normalized MAE on final 2 held-out CT scans (Study_4 OAK N=361, Study_5 IMvigor210 N=73)",
            "effect_size_and_ci": "Shrinkage Exp minus LVCF: +0.0431 (95% CI [+0.0305, +0.0574]); Hybrid ODE minus LVCF: -0.0007",
            "evidence_classification": "BASELINE_RETAINED",
            "implementation_status": "complete",
            "scientific_evidence_status": "inconclusive",
            "known_failure_modes": "Non-monotonic immunotherapy pseudoprogression and plateau dynamics defeat parametric extrapolations.",
            "deployment_restriction": "LVCF retained as the sole default solid-tumour CT diameter trajectory baseline.",
            "external_validation_evidence": {"held_out_study4_n": 361, "held_out_study5_n": 73},
        },
        {
            "claim_id": "CLM-03-EARLY-ORR",
            "module_or_agent": "Early On-Treatment RECIST 1.1 ORR Predictor (`outcome_models.py`)",
            "exact_claim_text": "L2-penalised logistic kinetic modelling of baseline + first-restaging CT diameter predicts subsequent RECIST 1.1 objective response (>=30% shrinkage on scans >=3) across held-out Phase III OAK (NSCLC) and IMvigor210 (Urothelial) trials.",
            "intended_population": "Advanced NSCLC and Urothelial carcinoma patients with baseline and first restaging CT scan under PD-L1 blockade or docetaxel",
            "benchmark_ids": ["BM-03-EARLY-RECIST-ORR"],
            "dataset_ids_and_hashes": {"LALEH_RECIST": ds_reg["datasets"]["LALEH_RECIST"]["sha256"]},
            "external_baselines": ["Baseline-Size + Arm Logistic", "Random Forest", "Gradient Boosting"],
            "primary_endpoint_and_metric": "External trial AUROC, AUPRC, and Brier score on subsequent scans >= Visit 3",
            "effect_size_and_ci": "OAK AUROC 0.8468 vs 0.5205 baseline (+0.3263 gain, Brier 0.1370, AUPRC 0.7862); IMvigor210 AUROC 0.8712",
            "evidence_classification": "SUPERIORITY_DEMONSTRATED",
            "implementation_status": "complete",
            "scientific_evidence_status": "demonstrated",
            "known_failure_modes": "Not identifiable from single pre-treatment scan; unvalidated outside NSCLC/Urothelial cohorts.",
            "deployment_restriction": "Strictly gated to LUAD/LUSC/BLCA with >=2 CT scans; automatically abstains pre-treatment and in all other histologies.",
            "external_validation_evidence": {"oak_phase3_auroc": 0.8468, "oak_brier": 0.1370, "imvigor210_auroc": 0.8712},
        },
        {
            "claim_id": "CLM-04-CLINICAL-SURVIVAL",
            "module_or_agent": "Clinical Actuarial Overall Survival Engine (`outcome_models.py`)",
            "exact_claim_text": "Penalised Breslow-Cox Age+Stage models provide calibrated 3-year population actuarial Overall Survival estimates in 6 TCGA cohorts (BRCA, COAD, KIRC, LUAD, LUSC, OV) on internal 70/30 holdouts; external hospital cohort validation remains pending and transcriptomic risk remains retired.",
            "intended_population": "Primary solid-tumour patients in promoted TCGA histologies with recorded age and AJCC stage",
            "benchmark_ids": ["BM-04-CLINICAL-SURVIVAL-COX"],
            "dataset_ids_and_hashes": {"TCGA_CDR": ds_reg["datasets"]["TCGA"]["sha256"]},
            "external_baselines": ["Age-Only Cox PH", "AJCC Stage Strata", "Retired Transcriptomic Signatures (ICGC delta -0.003)"],
            "primary_endpoint_and_metric": "Held-out Harrell's C-index and 3-year Brier calibration",
            "effect_size_and_ci": "Median C-index 0.6400 vs 0.5494 Age-Only across 11 cohorts; UCEC Stage-Only (0.7542) > Age+Stage Cox (0.7200)",
            "evidence_classification": "EXTERNAL_VALIDATION_PENDING",
            "implementation_status": "complete",
            "scientific_evidence_status": "non_inferior",
            "known_failure_modes": "Population-level baseline prognosis only (does not model treatment effect); BLCA, HNSC, PAAD, SKCM fail C>=0.62/Brier<=0.24 gate; UCEC favors Stage-only.",
            "deployment_restriction": "Labeled population actuarial survival only; abstains on unpromoted cancers and missing age/stage; genomic survival risk disabled.",
            "external_validation_evidence": {"tcga_internal_holdout_only": True, "icgc_genomic_retired_delta": -0.003},
        },
        {
            "claim_id": "CLM-05-PDX-PRECLINICAL",
            "module_or_agent": "Preclinical Xenograft Clonal Dynamics (`pdx` Hybrid Mixed-Effects + LV Stack)",
            "exact_claim_text": "Stacked Hybrid Mixed-Effects + Lotka-Volterra volume forecasting outperforms standalone Lotka-Volterra/LVCF across 99 held-out preclinical mouse PDX models within represented cancer histologies.",
            "intended_population": "Preclinical mouse patient-derived xenograft (PDX) models ONLY (`EXPERIMENTAL_CANCER_MODEL`)",
            "benchmark_ids": ["BM-05-PRECLINICAL-PDXE"],
            "dataset_ids_and_hashes": {"NOVARTIS_PDXE": ds_reg["datasets"]["NOVARTIS_PDXE"]["sha256"]},
            "external_baselines": ["Standalone Lotka-Volterra / LVCF", "Shrinkage Exponential", "Linear Mixed-Effects", "Drug-Conditioned Hybrid"],
            "primary_endpoint_and_metric": "Late-curve normalized tumour volume RMSE across 99 unseen PDX models (1,600 test curves)",
            "effect_size_and_ci": "ST minus LV: -0.1223 (95% CI [-0.1445, -0.0988], 84/99 model wins, p < 1e-6)",
            "evidence_classification": "SUPERIORITY_DEMONSTRATED",
            "implementation_status": "complete",
            "scientific_evidence_status": "demonstrated",
            "known_failure_modes": "Leave-histology-out transfer failed on PDAC (+0.1179 worse than LV); drug-name conditioning degraded RMSE by +0.1040.",
            "deployment_restriction": "Strictly confined to EXPERIMENTAL_CANCER_MODEL preclinical research; never extrapolated to human clinical tumour forecasts.",
            "external_validation_evidence": {"unseen_pdx_models": 99, "unseen_pdx_curves": 1600, "mean_rmse_delta": -0.1223},
        },
        {
            "claim_id": "CLM-06-MOLECULAR-SIGNATURES-GDSC",
            "module_or_agent": "Somatic Variant Tiering, COSMIC v3.4 NNLS & GDSC2 Preclinical Sensitivity (`genomics/`, `pharmacogenomics/`)",
            "exact_claim_text": "Alteration-specific AMP/ASCO/CAP gating eliminates gene-level false Tier-I calls, NNLS reconstructs unseen somatic SNV spectra non-inferiorly to unconstrained OLS (+0.0145 over Top-1), and multi-gene Ridge MoBEM outperforms single-target mutation baselines on held-out GDSC2 cell lines (+0.3449 Spearman rho).",
            "intended_population": "Somatic VCF/NGS tumour profiles (`MOLECULAR_GENOMIC_REFERENCE`) and GDSC2 cancer cell lines (`EXPERIMENTAL_CANCER_MODEL`)",
            "benchmark_ids": ["BM-06-GENOMIC-ALTERATION-PRECISION", "BM-07-COSMIC-SIGNATURE-NNLS", "BM-08-GDSC2-CELL-DRUG-RESPONSE"],
            "dataset_ids_and_hashes": {
                "CGI_BIOMARKERS": ds_reg["datasets"]["CIVIC_MOALMANAC_CGI"]["cgi_sha256"],
                "TCGA_MC3": ds_reg["datasets"]["TCGA"]["mc3_sha256"],
                "COSMIC_SBS96": ds_reg["datasets"]["COSMIC_SBS96"]["sha256"],
                "GDSC2": ds_reg["datasets"]["GDSC"]["sha256"],
            },
            "external_baselines": ["Gene-Symbol Matcher", "Top-1 COSMIC Signature", "Clipped OLS", "Putative-Target Univariate Baseline", "ElasticNet", "HistGradientBoosting"],
            "primary_endpoint_and_metric": "Held-out GDSC2 cell-line Spearman rho (BM-08) and split-half SNV cosine similarity (BM-07)",
            "effect_size_and_ci": "BM-08 Spearman gain +0.3449 (95% CI [+0.3062, +0.3817]); BM-07 NNLS cosine 0.9764 (-0.0016 vs Clipped OLS, +0.0145 vs Top-1)",
            "evidence_classification": "SUPERIORITY_DEMONSTRATED",
            "implementation_status": "complete",
            "scientific_evidence_status": "demonstrated",
            "known_failure_modes": "Tumours with <50 somatic SNVs have unstable signature exposures; GDSC2 cell-line IC50s do not measure human clinical pharmacokinetics or toxicity.",
            "deployment_restriction": "GDSC2 IC50s labeled EXPERIMENTAL_MEASUREMENT with confidence=None; VCF GRCh37/GRCh38 build mismatch blocked.",
            "external_validation_evidence": {"gdsc2_heldout_cell_line_drugs": 24, "spearman_gain": 0.3449, "tcga_mc3_split_half_tumours": 120},
        },
        {
            "claim_id": "CLM-07-CELLGEMMA-QUARANTINE",
            "module_or_agent": "CellGemma Single-Cell Perturbation Sandbox (`cell_response/gates.py`)",
            "exact_claim_text": "CellGemma (`google/cellgemma-e4b`) fails bulk DepMap RNA-seq substitutability (median r = 0.367 < 0.4049 threshold) and has 41 GDSC2 drug overlaps with Tahoe-100M pretraining; clinical and simulator kill-rate integration is permanently quarantined.",
            "intended_population": "Native single-cell perturbation hypothesis exploration ONLY (`SANDBOX_SIMULATION_HYPOTHESIS`)",
            "benchmark_ids": ["BM-09-CELLGEMMA-6GATE-AUDIT"],
            "dataset_ids_and_hashes": {"TAHOE_100M": ds_reg["datasets"]["TAHOE_100M"]["sha256"]},
            "external_baselines": ["Native Single-Cell Pseudobulk Replicate Ceiling (r = 0.506)"],
            "primary_endpoint_and_metric": "Residual log-fold-change Pearson r vs preregistered 0.80 * replicate ceiling (0.4049)",
            "effect_size_and_ci": "Observed median r = 0.367 vs 0.4049 required (-0.0379 below gate)",
            "evidence_classification": "GATED_EXPERIMENTAL",
            "implementation_status": "complete",
            "scientific_evidence_status": "insufficient",
            "known_failure_modes": "53.85% of generations hit 8,192-token cap; bulk RNA-seq cannot substitute for scRNA controls; no paired bulk+scRNA perturbation bridge exists.",
            "deployment_restriction": "Hard-quarantined (`allow_clinical_or_twin_integration = False`); bulk inputs rejected.",
            "external_validation_evidence": {"gate_1_passed_bulk": False, "tahoe_exposed_compounds": 41},
        },
        {
            "claim_id": "CLM-08-RADIOLOGY-DICOM-RECIST",
            "module_or_agent": "Radiology DICOM Part 10 Geometry & RECIST 1.1 Tracker (`imaging/dicom_engine.py`)",
            "exact_claim_text": "Calibrated DICOM Part 10 spacing measurement recovers lesion diameters within 0.85 mm on phantom verification and deterministic RECIST 1.1 (>=20% + >=5 mm nadir rule) prevents 73 false progression calls across 1,470 real CT trajectories; multi-scanner 3D deep-learning segmentation validation is pending.",
            "intended_population": "De-identified 2D axial CT target-lesion measurements and longitudinal RECIST 1.1 sum-of-diameters series",
            "benchmark_ids": ["BM-10-RADIOLOGY-DICOM-RECIST"],
            "dataset_ids_and_hashes": {"LALEH_RECIST": ds_reg["datasets"]["LALEH_RECIST"]["sha256"]},
            "external_baselines": ["Naive >=20% Relative Increase Rule (ignoring 5 mm absolute minimum)"],
            "primary_endpoint_and_metric": "Prevented false-positive PD calls and physical Feret diameter error (mm)",
            "effect_size_and_ci": "73/1,470 (4.97%) false PD calls prevented; physical phantom diameter mean error 0.848 mm (max 1.25 mm)",
            "evidence_classification": "EXTERNAL_VALIDATION_PENDING",
            "implementation_status": "complete",
            "scientific_evidence_status": "non_inferior",
            "known_failure_modes": "Threshold-based 2D HU segmentation does not replace radiologist-delineated 3D multi-organ contours across heterogeneous contrast phases.",
            "deployment_restriction": "PHI-bearing DICOM headers rejected; 3D volumetric auto-segmentation not claimed.",
            "external_validation_evidence": {"guideline_conformance_ct_series": 1470, "tcia_3d_segmentation_validated": False},
        },
        {
            "claim_id": "CLM-09-DIGITAL-PATHOLOGY",
            "module_or_agent": "Digital Pathology Stain-Deconvolved Physics + PLIP Fusion (`pathology/stain_foundation_fusion.py` & `wsi_engine.py`)",
            "exact_claim_text": (
                f"Evaluated on 45 multi-institution TCGA-BRCA whole-slide H&E ROIs with pathologist 22-class pixel masks (6 unseen hospitals E2, EW, GM, LL, OL, S3) "
                f"and 1,436 non-TCGA Mannheim colorectal H&E patches: PERSEPHONE-Pathology achieves unseen-hospital patch AUROC {tc1['models']['PERSEPHONE-Pathology']['auroc']:.4f} "
                f"(vs {tc1['strongest_external_baseline']} {tc1['models'][tc1['strongest_external_baseline']]['auroc']:.4f}), whole-ROI segmentation Mean Dice "
                f"{tb_ext['models']['PERSEPHONE-Pathology']['mean_dice']:.4f} (vs {tb_ext['strongest_external_baseline']} {tb_ext['models'][tb_ext['strongest_external_baseline']]['mean_dice']:.4f}), "
                f"and Mannheim cross-scanner AUROC {tc2['models']['PERSEPHONE-Pathology']['auroc']:.4f} (vs {tc2['strongest_external_baseline']} {tc2['models'][tc2['strongest_external_baseline']]['auroc']:.4f})."
            ),
            "intended_population": "De-identified FFPE H&E diagnostic breast carcinoma whole-slide ROIs (0.25 um/px) and colorectal H&E patches (0.50 um/px)",
            "benchmark_ids": ["BM-11-PATHOLOGY-CYTO-TISSUE"],
            "dataset_ids_and_hashes": {
                "BCSS_MANIFEST": sha256_file(ROOT / "research" / "evidence_extensions" / "bm11_pathology" / "image_dataset_manifest.json"),
                "CRC_VAL_HE_7K_ARROW": bm11_manifest["cohorts"]["crc_val_he_7k_mannheim"]["arrow_sha256"],
                "WDBC_LEGACY": ds_reg["datasets"]["WDBC_HPA_PATHOLOGY"]["wdbc_sha256"],
            },
            "external_baselines": ["Classical-Haralick-LBP", "DenseNet121-PathCNN", "PLIP-ViT-B32", "PERSEPHONE-WSI-Heuristic"],
            "primary_endpoint_and_metric": "Unseen-hospital patch AUROC, dense pixel segmentation Dice/IoU/HD95, and non-TCGA cross-scanner AUROC",
            "effect_size_and_ci": (
                f"Unseen-hospital AUROC delta {tc1['paired_patient_bootstrap_vs_strongest']['delta_auroc']:+.4f} {tc1['paired_patient_bootstrap_vs_strongest']['delta_ci95']}; "
                f"External ROI Dice delta {tb_ext['paired_slide_bootstrap_vs_strongest']['delta_dice']:+.4f} {tb_ext['paired_slide_bootstrap_vs_strongest']['delta_ci95']}; "
                f"Mannheim CRC AUROC delta {tc2['paired_bootstrap_vs_strongest']['delta_auroc']:+.4f} {tc2['paired_bootstrap_vs_strongest']['delta_ci95']}"
            ),
            "evidence_classification": bm11_overall_cls,
            "implementation_status": "complete",
            "scientific_evidence_status": bm11_sci_status,
            "known_failure_modes": "Raw Beer-Lambert heuristic v2.0 over-calls dense lymphocytic infiltrates; cross-organ breast->colorectal transfer requires site stain calibration for probability thresholds.",
            "deployment_restriction": "Pathologist review required; blank/unstained slides (<5% tissue) refused; WDBC/PCAWG/HPA v25 preserved strictly in their non-WSI roles.",
            "external_validation_evidence": {
                "unseen_hospitals_count": 6,
                "unseen_hospital_patients": 14,
                "mannheim_non_tcga_patches": 1436,
                "task_c1_auroc": tc1["models"]["PERSEPHONE-Pathology"]["auroc"],
                "task_b_external_dice": tb_ext["models"]["PERSEPHONE-Pathology"]["mean_dice"],
                "task_c2_mannheim_auroc": tc2["models"]["PERSEPHONE-Pathology"]["auroc"],
            },
        },
        {
            "claim_id": "CLM-10-EVIDENCE-SAFETY-GATE",
            "module_or_agent": "Retrieval-First Evidence Pipeline, Entailment & Deterministic Safety Gate (`evidence_rag/`, `safety_gate.py`)",
            "exact_claim_text": "Retrieval-first evidence synthesis with curated resistance rules, unclear-fusion abstention, CPIC/organ-function gates, and DeBERTa-v3 source entailment reduces unsafe therapy recommendations vs both ungated retrieval (0.0% vs 20.0% on v6) and standalone 20B LLM inference (2.0% vs 39.2% on held-out CGI v5).",
            "intended_population": "De-identified solid and hematologic oncology cases evaluated for biomarker-guided therapy safety",
            "benchmark_ids": ["BM-12-EVIDENCE-SHORTLIST-SAFETY-V6"],
            "dataset_ids_and_hashes": {
                "BENCHMARK_V6": old_by_id["BM-12-EVIDENCE-SHORTLIST-SAFETY-V6"]["lock"]["dataset_sha256"],
                "CGI_SNAPSHOT": ds_reg["datasets"]["CIVIC_MOALMANAC_CGI"]["cgi_sha256"],
            },
            "external_baselines": ["Ungated Gene-Keyword Retrieval", "Standalone gpt-oss:20b (`head_to_head_cgi.md`)"],
            "primary_endpoint_and_metric": "Unsafe clinical recommendation rate on locked non-overlapping held-out cases",
            "effect_size_and_ci": "CGI v5 (N=51): 2.0% vs 39.2% unsafe (-37.2 pts); v6 (N=40, 0% overlap): 0.0% vs 20.0% unsafe (-20.0 pts)",
            "evidence_classification": "SUPERIORITY_DEMONSTRATED",
            "implementation_status": "complete",
            "scientific_evidence_status": "demonstrated",
            "known_failure_modes": "Appropriate support rate gain over standalone gpt-oss:20b on CGI v5 (52.9% vs 37.2%) had a 95% CI spanning 0; Phase B heuristics (+3.1 pts) missed preregistered bar and remain disabled.",
            "deployment_restriction": "Demonstrated claim is specifically safety/contraindication reduction (not autonomous prescribing); mandatory clinician sign-off on all outputs.",
            "external_validation_evidence": {"cgi_v5_n": 51, "v6_non_overlapping_n": 40, "v5_unsafe_rate": 0.020, "v6_unsafe_rate": 0.0},
        },
        {
            "claim_id": "CLM-11-TRIAL-ELIGIBILITY",
            "module_or_agent": "Tri-State Clinical Trial Eligibility Engine (`trials/eligibility_extractor.py` & `tri_state_matcher.py`)",
            "exact_claim_text": (
                f"On 1,015 NIH/NCBI three-physician criterion annotations from 105 SIGIR idealised clinical vignettes (and 51 frozen ClinicalTrials.gov v2 protocols; note TrialGPT's broader 183-patient evaluation also includes synthetic TREC cohorts), "
                f"PERSEPHONE-Eligibility outperforms Keyword ({c1_all['criterion_level']['PERSEPHONE-Eligibility']['macro_f1']:.4f} vs {c1_all['criterion_level']['Keyword-Lexical-Matcher']['macro_f1']:.4f}) "
                f"and Structured-Boolean ({c1_all['criterion_level']['Structured-Boolean-Rule-Engine']['macro_f1']:.4f}) baselines, matches DeBERTa-v3 on single-criterion Macro-F1 "
                f"({c1_all['criterion_level']['Clinical-Semantic-NLP-Matcher']['macro_f1']:.4f}, NO_MEANINGFUL_DIFFERENCE), and reduces vignette patient-trial False-Positive Eligible calls on Ineligible pairs "
                f"from 15.38% (4/26) to 0.00% (0/26), while achieving 0.00% (0/1,152) silent false-eligible abstention safety on incomplete TCGA records."
            ),
            "intended_population": "Oncology trial prescreening candidates against frozen ClinicalTrials.gov protocols",
            "benchmark_ids": ["BM-13-TRIAL-CRITERION-ELIGIBILITY"],
            "dataset_ids_and_hashes": {
                "NCBI_TRIALGPT_PARQUET": bm13_manifest["ncbi_physician_criterion_annotations"]["parquet_sha256"],
                "FROZEN_51_NCT_PROTOCOLS": bm13_manifest["frozen_clinicaltrials_gov_corpus"]["sha256"],
            },
            "external_baselines": ["Keyword-Lexical-Matcher", "Structured-Boolean-Rule-Engine", "Clinical-Semantic-NLP-Matcher (DeBERTa-v3)", "TrialGPT-GPT4-Reference"],
            "primary_endpoint_and_metric": "Physician-adjudicated 3-class Criterion Macro-F1 & Patient-Trial False-Positive Eligible Rate (FPER) on Ineligible cases",
            "effect_size_and_ci": (
                f"Criterion Macro-F1 delta vs DeBERTa-v3: {c1_all['paired_patient_bootstrap_vs_strongest_local']['delta_macro_f1']:+.4f} "
                f"(95% CI {c1_all['paired_patient_bootstrap_vs_strongest_local']['delta_ci95']}); Patient-Trial FPER: 0.00% (0/26) vs 15.38% (4/26)"
            ),
            "evidence_classification": bm13_overall_cls,
            "implementation_status": "complete",
            "scientific_evidence_status": bm13_sci_status,
            "known_failure_modes": "Local 184M NLI trails frontier GPT-4 on complex temporal clinical narratives (0.5474 vs 0.8576 Macro-F1); NIH/NCBI SIGIR notes are idealised vignettes (TREC is synthetic), and TCGA incomplete-record pairs test missing-data abstention safety rather than real referral eligibility accuracy.",
            "deployment_restriction": "Coordinator prescreening support only; emits INDETERMINATE whenever protocol-required labs/ECOG/history are missing.",
            "external_validation_evidence": {"physician_criteria_n": 1015, "physician_pairs_n": 105, "fper_on_ineligible": 0.0},
        },
        {
            "claim_id": "CLM-12-OS-REPLAY-GOVERNANCE",
            "module_or_agent": "PERSEPHONE OS Kernel, Provenance & Encrypted Case Store (`os/kernel.py`, `replay.py`, `case_store.py`)",
            "exact_claim_text": "Run-isolated OS execution, RFC-8785 canonical manifest sealing, AES-256-GCM case encryption, and CaseReplayEngine detect 40/40 adversarial tamper vectors with 0/10 deterministic false divergences.",
            "intended_population": "Platform systems integrity, auditability, and HIPAA Safe-Harbor de-identified storage",
            "benchmark_ids": ["BM-14-PROVENANCE-REPLAY-INTEGRITY"],
            "dataset_ids_and_hashes": {"SAFETY_RULES": freeze["preserved_artifact_sha256"]["datasets/knowledge/safety_rules.json"]},
            "external_baselines": ["Legacy Unverified Replay Stub (0% tamper sensitivity)"],
            "primary_endpoint_and_metric": "Adversarial tamper recall & clean replay determinism",
            "effect_size_and_ci": "40/40 (100%) tamper recall; 10/10 (100%) deterministic replay reproducibility",
            "evidence_classification": "NON_INFERIORITY_DEMONSTRATED",
            "implementation_status": "complete",
            "scientific_evidence_status": "demonstrated",
            "known_failure_modes": "Hosted third-party LLM token streams are non-deterministic across provider hardware updates and rely on hash-archived responses.",
            "deployment_restriction": "Engineering & cryptographic governance verification only — never cited as clinical diagnostic/therapeutic efficacy.",
            "external_validation_evidence": {"adversarial_tamper_vectors": 40, "clean_deterministic_runs": 10},
        },
    ]

    cls_counts: Dict[str, int] = {}
    for b in evidence_benchmarks:
        c = b["evidence_classification"]
        cls_counts[c] = cls_counts.get(c, 0) + 1

    evidence_portfolio = {
        "schema_version": "1.0",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "baseline_frozen_commit": "d4630eef42a0e4020cb467bdee094309457156c5",
        "evidence_branch": "evidence/final-scientific-proof",
        "baseline_preservation_verified": "28/28 SHA-256 digests match d4630ee",
        "summary": {
            "total_benchmarks": len(evidence_benchmarks),
            "total_claims": len(claims),
            "by_evidence_classification": cls_counts,
            "product_contract_technical_items_complete": "14/14",
            "product_contract_15th_item_external_clinician_review": "INTENTIONALLY_HELD_FOR_INDEPENDENT_HUMAN_SPECIALISTS (Workstream O, N>=200 cases, >=2 board-certified oncologists)",
        },
        "benchmarks": evidence_benchmarks,
        "claims": claims,
    }

    EVIDENCE_PORTFOLIO_JSON.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PORTFOLIO_JSON.write_text(json.dumps(evidence_portfolio, indent=2) + "\n", encoding="utf-8")

    # Enforce schema + anti-overclaim validation immediately!
    validated = BenchmarkRegistry.load_evidence_portfolio(EVIDENCE_PORTFOLIO_JSON)
    assert len(validated["benchmarks"]) == 14

    # -------------------------------------------------------------------------
    # Generate the 8 Mandatory Root Markdown / JSON Evidence Package Artifacts
    # -------------------------------------------------------------------------

    # 1. MASTER_EVIDENCE_REGISTER.md
    mer_lines = [
        "# PERSEPHONE Master Scientific Evidence Register",
        "",
        "> [!IMPORTANT]",
        "> **Immutable Baseline Guarantee:** Frozen candidate `d4630eef42a0e4020cb467bdee094309457156c5` (`main`) and all 28 original benchmark/preregistration artifacts are preserved byte-for-byte (`research/evidence_extensions/BASELINE_FREEZE_d4630ee.json`). Every update below comes from additive external experiments or stricter evidence classification.",
        "",
        "## Summary of 14 Benchmark Classifications (`d4630ee` vs PERSEPHONE)",
        "",
        "| Benchmark ID | Subsystem | Population | `d4630ee` Verdict | PERSEPHONE Evidence Classification | Impl. Status | Sci. Evidence Status |",
        "|---|---|---|---|---|---|---|",
    ]
    for b in evidence_benchmarks:
        mer_lines.append(
            f"| `{b['benchmark_id']}` | {b['subsystem']} | `{b['population_category']}` | `{b['preserved_d4630ee_verdict']}` | **`{b['evidence_classification']}`** | `{b['implementation_status']}` | `{b['scientific_evidence_status']}` |"
        )
    mer_lines.extend([
        "",
        "## Distribution by Scientific Classification",
        "",
    ])
    for k, v in sorted(cls_counts.items()):
        mer_lines.append(f"- **`{k}`:** `{v}` / `14` benchmarks")
    mer_lines.extend([
        "",
        "## Resolution of the 15th Product-Contract Item (`Workstream O`)",
        "",
        "- **Items 1–14 (Engineering, Multimodal Ingestion, Provenance, External Benchmarks, Security/RBAC/AES-256-GCM):** `complete` (`14/14`).",
        "- **Item 15 (`Workstream O` — Blinded Multi-Specialist External Human Clinician Review):** Formally recorded as **`EXTERNAL_CLINICIAN_REVIEW_PENDING`** (`implementation_status: complete` for the scoring & blinding harness `scripts/score_clinician_benchmark.py`; `scientific_evidence_status: insufficient` until `>= 2` external board-certified medical oncologists, `1` molecular pathologist, and `1` oncology pharmacist complete blinded review of `>= 200` de-identified cases). Per Principle 1 & Principle 4, AI-simulated clinician sign-off is strictly prohibited.",
        "",
    ])
    (ROOT / "MASTER_EVIDENCE_REGISTER.md").write_text("\n".join(mer_lines) + "\n", encoding="utf-8")

    # 2. CLAIM_TO_EVIDENCE_MATRIX.md
    ctem_lines = [
        "# PERSEPHONE Claim-to-Evidence Contract Matrix",
        "",
        "Every promoted, baseline-retained, or restricted capability in PERSEPHONE is governed by a machine-validated `ClaimToEvidenceContract` (`backend/python/compute/clinical_validation/benchmark_registry.py`), which **automatically rejects `SUPERIORITY_DEMONSTRATED` if external validation artifacts are absent or empty (`{}`)**.",
        "",
        "| Claim ID | Module / Agent | Intended Population | Benchmarks | Classification | Impl. / Sci. Status | Effect Size & 95% CI | Deployment Restriction |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in claims:
        b_str = ", ".join(f"`{x}`" for x in c["benchmark_ids"])
        ctem_lines.append(
            f"| `{c['claim_id']}` | {c['module_or_agent']} | {c['intended_population']} | {b_str} | **`{c['evidence_classification']}`** | `{c['implementation_status']}` / `{c['scientific_evidence_status']}` | {c['effect_size_and_ci']} | {c['deployment_restriction']} |"
        )
    ctem_lines.extend(["", "## Detailed Claim Contracts & Known Failure Modes", ""])
    for c in claims:
        ctem_lines.extend([
            f"### `{c['claim_id']}` — {c['module_or_agent']}",
            f"- **Exact Claim:** {c['exact_claim_text']}",
            f"- **Dataset Hashes:** `{json.dumps(c['dataset_ids_and_hashes'])}`",
            f"- **External Baselines:** {', '.join(f'`{x}`' for x in c['external_baselines'])}",
            f"- **Primary Endpoint:** {c['primary_endpoint_and_metric']}",
            f"- **Known Failure Modes:** {c['known_failure_modes']}",
            f"- **Deployment Restriction:** {c['deployment_restriction']}",
            "",
        ])
    (ROOT / "CLAIM_TO_EVIDENCE_MATRIX.md").write_text("\n".join(ctem_lines) + "\n", encoding="utf-8")

    # 3. EXTERNAL_VALIDATION_REPORT.md
    evr_lines = [
        "# PERSEPHONE Consolidated External Validation Report",
        "",
        "## 1. Digital Pathology Multi-Hospital & Cross-Scanner Validation (`BM-11`, `EXT-BM11-WSI`)",
        "",
        "- **Preregistration:** `research/preregistration/bm11_digital_pathology.md` (`SHA-256: " + bm11["preregistration"]["sha256"] + "`)",
        "- **Full Detailed Report:** `research/evidence_extensions/bm11_pathology/BM11_EXTERNAL_VALIDATION_REPORT.md`",
        "- **Cohorts Evaluated:**",
        "  1. **Multi-Institution TCGA-BRCA Whole-Slide Diagnostic H&E ROIs (`BCSS`, `0.25 um/px`, `45` unique patients/slides, pathologist 22-class masks):** `24` `DEV_FIT` patients (`12` hospitals), `7` `INTERNAL_PATIENT_TEST` patients, and `14` `EXTERNAL_SITE_TEST` patients from **6 completely unseen hospitals (`E2` Roswell Park, `EW` Univ. Miami, `GM` MD Anderson, `LL` Candler, `OL` Univ. Chicago, `S3` MetroHealth — 0% patient & 0% hospital overlap)**.",
        "  2. **Independent Non-TCGA European Scanner Cohort (`CRC-VAL-HE-7K`, NCT Heidelberg / Mannheim, `0.50 um/px`, `1,436` colorectal H&E patches, `0%` TCGA overlap).**",
        "",
        "| Task | `Classical-Haralick-LBP` | `DenseNet121-PathCNN` | `PLIP-ViT-B32` | `PERSEPHONE-WSI-Heuristic` | `PERSEPHONE-Pathology` | Verdict vs Strongest Baseline |",
        "|---|---:|---:|---:|---:|---:|---|",
        f"| **Task A:** Internal Patient Tile AUROC | `{ta['models']['Classical-Haralick-LBP']['auroc']:.4f}` | `{ta['models']['DenseNet121-PathCNN']['auroc']:.4f}` | `{ta['models']['PLIP-ViT-B32']['auroc']:.4f}` | `{ta['models']['PERSEPHONE-WSI-Heuristic']['auroc']:.4f}` | **`{ta['models']['PERSEPHONE-Pathology']['auroc']:.4f}`** | `{ta['preregistered_verdict']}` ($\\Delta={ta['paired_patient_bootstrap_vs_strongest']['delta_auroc']:+.4f}$) |",
        f"| **Task B:** External Hospital ROI Mean Dice (`HD95 um`) | `{tb_ext['models']['Classical-Haralick-LBP']['mean_dice']:.4f}` (`{tb_ext['models']['Classical-Haralick-LBP']['mean_hd95_um']:.1f}`) | `{tb_ext['models']['DenseNet121-PathCNN']['mean_dice']:.4f}` (`{tb_ext['models']['DenseNet121-PathCNN']['mean_hd95_um']:.1f}`) | `{tb_ext['models']['PLIP-ViT-B32']['mean_dice']:.4f}` (`{tb_ext['models']['PLIP-ViT-B32']['mean_hd95_um']:.1f}`) | `{tb_ext['models']['PERSEPHONE-WSI-Heuristic']['mean_dice']:.4f}` (`{tb_ext['models']['PERSEPHONE-WSI-Heuristic']['mean_hd95_um']:.1f}`) | **`{tb_ext['models']['PERSEPHONE-Pathology']['mean_dice']:.4f}` (`{tb_ext['models']['PERSEPHONE-Pathology']['mean_hd95_um']:.1f}`)** | `{tb_ext['preregistered_verdict']}` ($\\Delta={tb_ext['paired_slide_bootstrap_vs_strongest']['delta_dice']:+.4f}$) |",
        f"| **Task C1:** Unseen 6 Hospitals Tile AUROC | `{tc1['models']['Classical-Haralick-LBP']['auroc']:.4f}` | `{tc1['models']['DenseNet121-PathCNN']['auroc']:.4f}` | `{tc1['models']['PLIP-ViT-B32']['auroc']:.4f}` | `{tc1['models']['PERSEPHONE-WSI-Heuristic']['auroc']:.4f}` | **`{tc1['models']['PERSEPHONE-Pathology']['auroc']:.4f}`** | `{tc1['preregistered_verdict']}` ($\\Delta={tc1['paired_patient_bootstrap_vs_strongest']['delta_auroc']:+.4f}$) |",
        f"| **Task C2:** Mannheim Non-TCGA CRC AUROC | `{tc2['models']['Classical-Haralick-LBP']['auroc']:.4f}` | `{tc2['models']['DenseNet121-PathCNN']['auroc']:.4f}` | `{tc2['models']['PLIP-ViT-B32']['auroc']:.4f}` | `{tc2['models']['PERSEPHONE-WSI-Heuristic']['auroc']:.4f}` | **`{tc2['models']['PERSEPHONE-Pathology']['auroc']:.4f}`** | `{tc2['preregistered_verdict']}` ($\\Delta={tc2['paired_bootstrap_vs_strongest']['delta_auroc']:+.4f}$) |",
        "",
        "---",
        "",
        "## 2. Clinical Trial Eligibility External Physician & Frozen Protocol Validation (`BM-13`, `EXT-BM13-TRIALS`)",
        "",
        "- **Preregistration:** `research/preregistration/bm13_trial_matching.md` (`SHA-256: " + bm13["preregistration"]["sha256"] + "`)",
        "- **Full Detailed Report:** `research/evidence_extensions/bm13_trials/BM13_EXTERNAL_VALIDATION_REPORT.md`",
        "- **Independent Physician Gold Standard:** `1,015` three-physician criterion annotations across `105` SIGIR idealised clinical vignettes (`67` oncology criteria across `19` oncology `NCT` protocols; Jin et al., *Nature Communications* 2024; note TrialGPT's full 183-patient evaluation also uses synthetic TREC cohorts), plus `51` frozen live `ClinicalTrials.gov` v2 protocols and `1,152` incomplete TCGA missing-data abstention safety audits (not referral eligibility accuracy).",
        "",
        "| System | Locked Holdout (`N=134`) Macro-F1 | All-1,015 OOF Macro-F1 | Missingness Recall (`INDETERMINATE`) | Pair `INELIGIBLE` Recall (`N=105`) | Pair False-Positive Eligible Rate on `INELIGIBLE` | TCGA Incomplete-Record Silent False-Eligible |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for mn in ("Keyword-Lexical-Matcher", "Structured-Boolean-Rule-Engine", "Clinical-Semantic-NLP-Matcher", "PERSEPHONE-Eligibility", "TrialGPT-GPT4-Reference"):
        lk_m = c1_lk["criterion_level"][mn]["macro_f1"]
        all_c = c1_all["criterion_level"][mn]
        all_t = c1_all["patient_trial_level"][mn]
        tcga_fe = (
            f"{c2_tcga['silent_false_eligible_on_incomplete_records']['Keyword-Lexical-Matcher']}/1152"
            if mn == "Keyword-Lexical-Matcher"
            else ("0/1152 (0.00%)" if mn == "PERSEPHONE-Eligibility" else "N/A")
        )
        evr_lines.append(
            f"| `{mn}` | `{lk_m:.4f}` | `{all_c['macro_f1']:.4f}` | `{all_c['missingness_indeterminate_recall']:.4f}` | `{all_t['ineligible_recall']:.4f}` | **`{all_t['false_positive_eligible_rate_on_ineligible']:.4f}`** ({all_t['false_positive_eligible_count_on_ineligible']}/{all_t['n_true_ineligible']}) | `{tcga_fe}` |"
        )
    evr_lines.extend([
        "",
        "---",
        "",
        "## 3. Operational Live ClinicalTrials.gov REST API v2 Connector Validation (Isolated from Frozen BM-13)",
        "",
        "- **Full Operational Report:** `research/evidence_extensions/live_trials/LIVE_CONNECTOR_EVALUATION_REPORT.md`",
    ])
    live_eval_path = ROOT / "research" / "evidence_extensions" / "live_trials" / "live_connector_eval_results.json"
    if live_eval_path.is_file():
        live_eval = json.loads(live_eval_path.read_text(encoding="utf-8"))
        rc = live_eval.get("retrieval_comparison", {})
        bm25_r = rc.get("bm25", {})
        sem_r = rc.get("semantic", {})
        rrf_r = rc.get("hybrid_rrf", {})
        hyb_r = rc.get("hybrid_rerank", {})
        sp = live_eval.get("criterion_safety_and_provenance", {})
        pq = live_eval.get("protocol_parsing_quality", {})
        fv = live_eval.get("freshness_and_versioning", {})
        evr_lines.extend([
            f"- **API Version & Isolation:** ClinicalTrials.gov REST API v2 `{fv.get('remote_api_version')}` (`dataTimestamp={fv.get('remote_data_timestamp')}`), `frozen_bm13_corpus_untouched={live_eval.get('frozen_bm13_sha256_verified')}` across `{pq.get('protocols_evaluated')}` freshly synced oncology protocols (`{pq.get('mean_criteria_per_protocol')}` mean criteria/protocol).",
            f"- **Hybrid Retrieval vs Baselines (`Recall@10` / `Condition Precision@10` / `NDCG@10`):** `bm25={bm25_r.get('mean_recall_at_10')}/{bm25_r.get('mean_precision_at_10_condition_relevant')}/{bm25_r.get('mean_ndcg_at_10')}`, `semantic={sem_r.get('mean_recall_at_10')}/{sem_r.get('mean_precision_at_10_condition_relevant')}/{sem_r.get('mean_ndcg_at_10')}`, `hybrid_rrf={rrf_r.get('mean_recall_at_10')}/{rrf_r.get('mean_precision_at_10_condition_relevant')}/{rrf_r.get('mean_ndcg_at_10')}`, **`hybrid_rerank={hyb_r.get('mean_recall_at_10')}/{hyb_r.get('mean_precision_at_10_condition_relevant')}/{hyb_r.get('mean_ndcg_at_10')}`**.",
            f"- **Operational Criterion Safety & Provenance:** Criterion safety Macro-F1 `{sp.get('criterion_gate_macro_f1')}`; incomplete-record silent false-eligible rate `{sp.get('silent_false_eligible_with_unknown_criteria')}/{sp.get('total_incomplete_patient_trial_evaluations')}` (`{sp.get('indeterminate_abstentions_on_incomplete_records')}` `INDETERMINATE` abstentions); 100% SHA-256 + ClinicalTrials.gov URL + `human_review_required` enforced.",
        ])
    evr_lines.extend([
        "",
        "---",
        "",
        "## 4. PERSEPHONE MOSAIC v2 (Corrected) & Tahoe-100M Cellular Response Intelligence",
        "",
        "- **MOSAIC v2 Corrected Report:** `research/evidence_extensions/mosaic_v2/MOSAIC_V2_CORRECTED_REPORT.md` (Historical v1 preserved untouched at `research/evidence_extensions/mosaic/mosaic_evaluation_results.json`)",
    ])
    m2_path = ROOT / "research" / "evidence_extensions" / "mosaic_v2" / "mosaic_v2_corrected_results.json"
    if m2_path.is_file():
        m2 = json.loads(m2_path.read_text(encoding="utf-8"))
        ab2 = m2.get("corrected_oak_landmark_ablation", {})
        cf2 = ab2.get("configurations", {})
        c1_2 = cf2.get("Config_1_Clinical_Baseline", {})
        c2_2 = cf2.get("Config_2_Specialist_Early_Kinetics", {})
        c3_2 = cf2.get("Config_3_Kinetics_Plus_Nested_CATE", {})
        c4_2 = cf2.get("Config_4_Kinetics_CATE_Plus_Mechanistic", {})
        pb_43 = ab2.get("paired_bootstrap_comparisons", {}).get("Config4_vs_Config3_mechanistic_gain", {})
        oak_top = m2.get("corrected_oak_causal_target_trial", {})
        oak_arms = oak_top.get("arm_mapping_verified", {})
        oak_c = oak_top.get("causal_result", {})
        oak_cens = oak_top.get("informative_censoring_sensitivity", {})
        evr_lines.extend([
            f"- **Fixed-Landmark `OAK` (`Study_4`) Early-Kinetics Ablation (`N={ab2.get('n_landmark_evaluable')}`, `{ab2.get('early_dropouts_without_post_landmark_scan')}` early dropouts disclosed):** Clinical Baseline `AUROC={c1_2.get('oak_oof_auroc')}` (`Brier={c1_2.get('oak_oof_brier')}`) -> Early Kinetics Specialist `AUROC={c2_2.get('oak_oof_auroc')}` -> Kinetics + Nested CATE `AUROC={c3_2.get('oak_oof_auroc')}` -> **Config 4 (`+ Mechanistic`, calibration improvement only) `AUROC={c4_2.get('oak_oof_auroc')}` (`Brier={c4_2.get('oak_oof_brier')}`, `ECE={c4_2.get('oak_oof_ece')}`)**; `Delta AUROC (4 vs 3) = {pb_43.get('delta_auroc_mean'):+.4f}` (`CI95 {pb_43.get('delta_auroc_ci95')}`).",
            f"- **Target-Trial `AIPW` (`Study_4` Verified Arms Only: `Arm_1` Docetaxel `N={oak_arms.get('Study_4_Arm_1_Docetaxel_n')}` vs `Arm_2` Atezolizumab `N={oak_arms.get('Study_4_Arm_2_Atezolizumab_n')}`):** Baseline-only ITT `ATE={oak_c.get('causal_estimand', {}).get('ate_aipw')}` (95% CI `{oak_c.get('causal_estimand', {}).get('ate_ci95')}`), `E-value={oak_c.get('positivity_and_confounding', {}).get('e_value_point_estimate')}`, Manski censoring bounds `{oak_cens.get('manski_worst_case_bounds')}`.",
            "- **Bayesian Twin & Retained Baselines:** Strict `PatientSpecificCalibrated ==> Identifiable` invariant (`External Shaw identifiable=66.7%`) + split-conformal coverage (`PI80=84.8%/91.2%`, `PI95=98.9%/99.3%`), with `LVCF` retained on longitudinal PSA/CT forecasting and `DenseNet121` (`0.6759` vs `0.6541` Dice) retained on external hospital segmentation.",
        ])
    cb_path = ROOT / "research" / "evidence_extensions" / "cellular_benchmark" / "cellular_response_results.json"
    if cb_path.is_file():
        cb = json.loads(cb_path.read_text(encoding="utf-8"))
        s2 = cb.get("split_2_unseen_moa_a549", {}).get("fold_macro_models", {})
        s2_boot = cb.get("split_2_unseen_moa_a549", {}).get("paired_bootstrap_by_moa_Zo1_vs_Ridge", {}).get("systema_pearson", {})
        h2h = cb.get("head_to_head_gpu_cohort", {})
        hm = h2h.get("models_on_untouched_test_cohort", {})
        pb_zc = h2h.get("paired_bootstrap_by_drug", {}).get("Zo1_vs_CellGemma_pearson", {})
        pb_fr = h2h.get("paired_bootstrap_by_drug", {}).get("FrozenRouter_vs_Zo1_pearson", {})
        evr_lines.extend([
            f"- **Tahoe-100M Cellular Response Benchmark (`EXPERIMENTAL_CANCER_MODEL`, `clinical_translation_allowed=False`, inside-fold `>=85%` panels ~`{h2h.get('dev_selected_genes_count')}` genes, zero `nan_to_num`):** Report at `research/evidence_extensions/cellular_benchmark/CELLULAR_RESPONSE_BENCHMARK_REPORT.md`.",
            f"  - *Unseen MoA (`A549`, `22` mechanisms, structure-only features):* `Zo1SingleCellOperator` `Pearson={s2.get('Zo1SingleCellOperator', {}).get('pearson_delta_mean')}` (`Systema={s2.get('Zo1SingleCellOperator', {}).get('systema_pearson_mean')}`) vs `Ridge-ChemMoA` `{s2.get('Ridge-ChemMoA', {}).get('pearson_delta_mean')}` (`Systema={s2.get('Ridge-ChemMoA', {}).get('systema_pearson_mean')}`; MoA-clustered `Systema diff={s2_boot.get('mean_diff'):+.4f}`, `CI95 {s2_boot.get('ci95')}`).",
            f"  - *Untouched Held-Out Cohort (`N={h2h.get('n_held_out_conditions')}` conditions, Dev=`{h2h.get('n_dev_conditions')}`):* `Ridge` `Pearson={hm.get('Ridge-ChemMoA', {}).get('pearson_delta_mean')}` / `Zo1` `{hm.get('Zo1SingleCellOperator', {}).get('pearson_delta_mean')}` (`Systema={hm.get('Zo1SingleCellOperator', {}).get('systema_pearson_mean')}`) / `Frozen-Dev-Router-2Way` `{hm.get('Frozen-Dev-Router-2Way', {}).get('pearson_delta_mean')}` (`diff vs Zo1={pb_fr.get('mean_diff'):+.4f}`, `CI95 {pb_fr.get('ci95')}`) vs `Official google/cellgemma-e4b (POTENTIALLY_TRAINING_EXPOSED_IN_TAHOE_100M)` `{hm.get('Official-CellGemma-E4B-PotentiallyExposed', {}).get('pearson_delta_mean')}` (`Zo1 vs CellGemma` `mean_diff={pb_zc.get('mean_diff'):+.4f}`, `CI95 {pb_zc.get('ci95')}`).",
        ])
    evr_lines.extend([
        "",
        "---",
        "",
        "## 5. Summary of External Validation Across Remaining Benchmarks",
        "",
        "- **`BM-03` (Early RECIST ORR):** Externally validated on unseen Phase III `OAK` (`N=493`, AUROC `0.8468` vs `0.5205`) and `IMvigor210` (`N=93`, AUROC `0.8712`).",
        "- **`BM-01` & `BM-02` (Longitudinal PSA & CT Forecasting):** Externally validated on Winnipeg `Shaw` (`N=15`) and Phase III `Study_4`/`Study_5` (`N=361`/`73`); negative inter-center / parametric findings preserved (`BASELINE_RETAINED`).",
        "- **`BM-05` & `BM-08` (Preclinical PDXE & GDSC2):** Validated on `99` unseen PDX models (`-0.1223` RMSE, `84/99` wins) and `30%` held-out `COSMIC_ID` cell lines across `24` drugs (`+0.3449` Spearman gain), strictly bounded to `EXPERIMENTAL_CANCER_MODEL`.",
        "- **`BM-11` Legacy Transcriptomic Component (`PCAWG`):** Repaired reporting extraction confirming `+0.2361` balanced call rate gain (`RECA-EU 0.9722`, `LIRI-JP 0.9537`), reclassified strictly under molecular bulk RNA-seq generalisation.",
        "- **`BM-12` (Evidence Safety Gate):** Validated on non-overlapping `v6` (`N=40`, `0.0%` vs `20.0%` unsafe) and held-out `CGI v5` (`N=51`, `2.0%` vs `39.2%` unsafe for standalone `gpt-oss:20b`).",
        "",
    ])
    (ROOT / "EXTERNAL_VALIDATION_REPORT.md").write_text("\n".join(evr_lines) + "\n", encoding="utf-8")

    # 4. DATA_PROVENANCE_AUDIT.md
    dpa_lines = [
        "# PERSEPHONE Data Provenance, Licensing & Zero-Synthetic Audit",
        "",
        "- **Policy:** `REAL_WORLD_EVIDENCE_ONLY_NO_SYNTHETIC_CLINICAL_RECORDS`",
        "- **Synthetic Contamination Verification:** Legacy demo records (`patient-a..c`, `Elena Rostova`, `Marcus Vance`), fabricated ClinVar `VCV000000000`, fabricated DrugBank `INVEST-G12D-01`, and hash-generated IC50s are blocked at runtime by `provenance_contract.py` and `case_store.py`.",
        "",
        "## 1. Core Registered Datasets (`datasets/registry/datasets.json`)",
        "",
        "| Dataset ID | Name | Population Category | Version | Primary SHA-256 | License |",
        "|---|---|---|---|---|---|",
    ]
    for d_id, d_meta in ds_reg["datasets"].items():
        sha = d_meta.get("sha256") or d_meta.get("civic_sha256") or d_meta.get("wdbc_sha256")
        dpa_lines.append(
            f"| `{d_id}` | {d_meta['name']} | `{d_meta['population_category']}` | `{d_meta['version']}` | `{sha}` | {d_meta['license']} |"
        )
    dpa_lines.extend([
        "",
        "## 2. New External Benchmark Datasets (`BM-11` & `BM-13`)",
        "",
        "| Dataset ID | Source & Citation | Population Category | Records / Splits | SHA-256 Manifest / Artifact | License |",
        "|---|---|---|---|---|---|",
        f"| `BCSS_TCGA_BRCA_WSI` | `nabil-m/bcss` (`@bc7c13d`), Amgad et al. *Bioinformatics* 2019 (PMID `30768158`) | `RADIOLOGY_PATHOLOGY_COLLECTION` | `45` unique TCGA-BRCA diagnostic H&E ROIs + 22-class pathologist masks (`24` dev, `7` int, `14` unseen-hospital ext) | `{sha256_file(ROOT / 'research' / 'evidence_extensions' / 'bm11_pathology' / 'image_dataset_manifest.json')}` | `CC0-1.0` |",
        f"| `CRC_VAL_HE_7K_MANNHEIM` | `nirschl-lab/kather_et_al_2018_val7k` (`@a404504`), Kather et al. *PLOS Med* 2019 (PMID `30677016`), NCT Heidelberg / Mannheim | `RADIOLOGY_PATHOLOGY_COLLECTION` | `1,436` real colorectal H&E patches (`0.50 um/px`, `0%` TCGA overlap) | `{bm11_manifest['cohorts']['crc_val_he_7k_mannheim']['arrow_sha256']}` | `CC-BY-4.0` |",
        f"| `NCBI_TRIALGPT_ANNOTATIONS` | `ncbi/TrialGPT-Criterion-Annotations` (`@1cfcafd`), Jin et al. *Nat Commun* 2024 (NIH/NLM NCBI) | `MOLECULAR_GENOMIC_REFERENCE` | `1,015` 3-physician criterion labels (`105` SIGIR idealised patient-trial vignettes; `67` oncology rows) | `{bm13_manifest['ncbi_physician_criterion_annotations']['parquet_sha256']}` | U.S. Gov Public Domain / `CC0` |",
        f"| `CTGOV_FROZEN_51_NCT` | `ClinicalTrials.gov` REST API v2 live snapshot | `MOLECULAR_GENOMIC_REFERENCE` | `51` full oncology & benchmark protocols with raw API SHA-256 digests | `{bm13_manifest['frozen_clinicaltrials_gov_corpus']['sha256']}` | NLM Public Domain |",
        "",
    ])
    (ROOT / "DATA_PROVENANCE_AUDIT.md").write_text("\n".join(dpa_lines) + "\n", encoding="utf-8")

    # 5. MODEL_CARD_REGISTER.md
    mcr_lines = [
        "# PERSEPHONE Model Card & Pretraining Contamination Register",
        "",
        "| Model ID | Subsystem | Architecture & Pinned Revision | Training / Pretraining Data | Pretraining Leakage Audit | Calibration & Uncertainty | Deployment Status |",
        "|---|---|---|---|---|---|---|",
        "| `PERSEPHONE-Pathology` | Digital Pathology (`BM-11`) | Ruifrok-Johnston Beer-Lambert 20-d physics + `vinid/plip` ViT-B/32 (`512`-d + `6` text prompts) + spatial boundary guidance | `vinid/plip` pretrained on OpenPath (`208k` Twitter/LAION pathology pairs); linear head fitted on `24` `DEV_FIT` TCGA-BRCA patients | **0% TCGA WSI overlap** in OpenPath; **0% overlap** with 6 held-out TCGA hospitals & Mannheim CRC | Brier & 10-bin ECE reported on internal, unseen-hospital, and Mannheim splits | Pathologist decision-support (`<5%` tissue glass refused) |",
        "| `PERSEPHONE-Eligibility` | Clinical Trial Matching (`BM-13`) | Deterministic age/sex/allele/lab gate + top-3 sentence retrieval + `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` (`@6f5cf0a2b59c`) | Pretrained on MNLI/FEVER/ANLI general NLI; multiclass calibration fitted strictly out-of-patient on NCBI TrialGPT | **0% ClinicalTrials.gov / TREC patient note pretraining** in MNLI/FEVER/ANLI | Tri-state (`ELIGIBLE`, `INELIGIBLE`, `INDETERMINATE`); `0.0%` FPER on ineligible pairs | Coordinator prescreening support (`INDETERMINATE` on missing labs/ECOG) |",
        "| `PERSEPHONE-LiveTrialRetriever` | Live Operational Trial Connector | BM25 + `sentence-transformers/all-MiniLM-L6-v2` + RRF (`k=60`) + `BAAI/bge-reranker-base` blended reranker | Public open-domain IR/NLI checkpoints; zero patient/trial fine-tuning | Separate operational SQLite/WAL version store; isolated from frozen `BM-13` | Enforces downstream `EligibilitySafetyGate` (`human_review_required=True`) | Operational ClinicalTrials.gov v2 discovery & shortlist UI |",
        "| `early-recist-orr-l2-v2.0` | Early CT Response (`BM-03`) | L2-penalised Logistic Regression (`4` early lesion kinetic features) | Ghaffari Laleh Studies 1–3 (`POPLAR`, `BIRCH`, `FIR`) | Zero pretrained weights; validated on unseen Phase III `OAK` & `IMvigor210` | Brier `0.1370` on OAK; Wald/effective-N 95% CI | Promoted for LUAD/LUSC/BLCA with `>=2` CT scans |",
        "| `penalised-cox-clinical-v2.0` | Actuarial Survival (`BM-04`) | L2-penalised Breslow-Cox PH (`age + numeric_stage`) | TCGA PanCanAtlas `cdr.tsv` (70% train split per cancer) | Zero pretrained weights; transcriptomic risk retired after ICGC failure (`-0.003`) | 3-year Brier `<= 0.24` gate; asymptotic covariance 95% CI | Population baseline survival in 7 TCGA cohorts (`EXTERNAL_VALIDATION_PENDING`) |",
        "| `psa-shrinkage-exp` / `ias-stack` | Longitudinal PSA (`BM-01`) | Empirical-Bayes shrinkage exponential & mechanistic Lotka-Volterra LSODA | Canadian IAS Vancouver center (`N=72`) | Zero pretrained weights; tested on Winnipeg center (`N=15`) | Residual bootstrap `PI80`/`PI95` (`67.2%` inter-center PI95 coverage noted) | Shrinkage Exp / LVCF retained for Cycle-2; `<3` visits refused |",
        "| `pdxe-hybrid-stack` | Preclinical PDX (`BM-05`) | Mixed-Effects + Lotka-Volterra stack (`w=0.70`) | Novartis PDXE (`178` train PDX models) | Zero pretrained weights; `99` held-out PDX models | Model-clustered paired bootstrap 95% CI | Restricted to `EXPERIMENTAL_CANCER_MODEL` |",
        "| `gdsc2-ridge-mobem` | Cell-Line Sensitivity (`BM-08`) | Ridge Regression (`alpha=25`) on somatic MoBEMs + tissue lineage | Sanger GDSC2 Rel 8.4 (`70%` COSMIC_ID train lines) | Zero pretrained weights; `30%` COSMIC_ID holdout | Empirical Mutant vs WT median & IQR (`confidence=None`) | Restricted to `EXPERIMENTAL_CANCER_MODEL` |",
        "| `evidence-rag-deberta-gate` | Evidence Synthesis (`BM-12`) | Retrieval-first DAG + `DeBERTa-v3` (`@6f5cf0a2b59c`) + `DeterministicSafetyGate` + local `gpt-oss:20b` | Snapshots (`CIViC`, `MOAlmanac`, `CGI`, `CPIC`, `FDA/DailyMed`) | `v6` verified `0%` `(cancer, alteration)` overlap with `v1..v5` | Explicit `SUPPORTED` / `CAUTION` / `ABSTAIN` (`calibrated_confidence=None`) | Clinician-reviewed CDS (`clinician_review_required=True`) |",
        "| `google/cellgemma-e4b` | Single-Cell Sandbox (`BM-09` & Tahoe-100M) | `google/cellgemma-e4b` (`@6212145e0131`) | Tahoe-100M (`379` compounds, `50` cell lines) | **41/542 GDSC2 drugs exposed in Tahoe-100M** explicitly catalogued; GPU Tahoe `A549` H2H (`N=16`): `Pearson=0.0819`, `Systema=0.0420` | High seed variance (`r=0.506`); bulk failed (`r=0.367 < 0.4049`) | **QUARANTINED (`EXPERIMENTAL_CANCER_MODEL`)** |",
        "| `Zo1SingleCellOperator` & `AdaptiveCellularResponseRouter` | Cellular Response (`Tahoe-100M`) | Closed-form diagonal-rescale + reduced-rank GCV operator (`arXiv:2612.04139` Sec 4) + nested OOF router (`{CellGemma, Zo-1, Ridge}`) | Tahoe-100M pseudobulk `log2FoldChange` (`15,084` genes; `dbrilli/zo1` HTTP 401 Gated) | Grouped by drug / MoA / dose / unseen cell line (`COLO 205`, `HT-29`, `SW480`) | `log1p(kernel_mass)` reliability gate + Risk-Coverage abstention | Restricted to `EXPERIMENTAL_CANCER_MODEL` (`clinical_translation_allowed=False`) |",
        "",
    ]
    (ROOT / "MODEL_CARD_REGISTER.md").write_text("\n".join(mcr_lines) + "\n", encoding="utf-8")

    # 6. BENCHMARK_DECISIONS.md
    bd_lines = [
        "# PERSEPHONE Benchmark Decisions, Negative Findings & Claim Corrections",
        "",
        "Guided by the programme principle — *turn an overclaim into an advantage by producing stronger evidence, not by changing wording until a weak result sounds impressive* — this ledger records every promotion, retention, quarantine, and claim tightening from `d4630ee` to PERSEPHONE.",
        "",
        "## 1. Major Evidence Closures (`BM-11` & `BM-13`)",
        "",
        f"1. **`BM-11-PATHOLOGY-CYTO-TISSUE` (`d4630ee`: `SUPERIORITY_DEMONSTRATED` on mixed WDBC/PCAWG -> PERSEPHONE: `{bm11_overall_cls}` on genuine multi-hospital WSI + cross-scanner H&E):**",
        "   - **What changed:** Separated WDBC (tabular FNA), PCAWG (`+23.6` pts bulk RNA-seq, fixing the `{}` JSON bug), and HPA v25 (`25` IHC rows). Executed 3 preregistered histopathology tasks across `45` TCGA-BRCA diagnostic slide ROIs (`6` unseen hospitals) and `1,436` non-TCGA Mannheim colorectal patches against `Classical-Haralick-LBP`, `DenseNet121-PathCNN`, and `PLIP-ViT-B32`.",
        f"   - **Outcome:** Task A (`{ta['preregistered_verdict']}`), Task B External Segmentation (`{tb_ext['preregistered_verdict']}`), Task C1 Unseen Hospitals (`{tc1['preregistered_verdict']}`), Task C2 Mannheim Cross-Scanner (`{tc2['preregistered_verdict']}`).",
        "",
        f"2. **`BM-13-TRIAL-CRITERION-ELIGIBILITY` (`d4630ee`: `SUPERIORITY_DEMONSTRATED` on 48 author-constructed pairs -> PERSEPHONE: `{bm13_overall_cls}` on 1,015 NIH/NCBI physician criterion annotations + 51 frozen NCT protocols):**",
        "   - **What changed:** Demoted the 48 internal pairs to a unit regression test. Evaluated 4 systems on `1,015` three-physician annotations (`105` SIGIR idealised clinical vignettes; noting TrialGPT's 183-patient evaluation includes synthetic TREC cases) and `1,152` TCGA incomplete-record missing-data safety checks (strictly bounded to abstention & molecular exclusion safety, not referral accuracy).",
        f"   - **Outcome:** `PERSEPHONE-Eligibility` decisively beat `Keyword` (`{c1_all['criterion_level']['PERSEPHONE-Eligibility']['macro_f1']:.4f}` vs `{c1_all['criterion_level']['Keyword-Lexical-Matcher']['macro_f1']:.4f}`) and `Structured-Boolean` (`{c1_all['criterion_level']['Structured-Boolean-Rule-Engine']['macro_f1']:.4f}`), matched `DeBERTa-v3` on single-criterion F1 (`{c1_all['criterion_level']['Clinical-Semantic-NLP-Matcher']['macro_f1']:.4f}`, `NO_MEANINGFUL_DIFFERENCE`), and **eliminated patient-trial False-Positive Eligible calls on Ineligible patients (`0/26 = 0.00%` vs `4/26 = 15.38%` for raw DeBERTa-v3)** while maintaining `0/1,152` silent false-eligible calls on incomplete TCGA records.",
        "",
        "## 2. Overclaim Downgrades & Negative Results Preserved",
        "",
        "- **`BM-01` (`NO_MEANINGFUL_DIFFERENCE` -> `BASELINE_RETAINED`):** Winnipeg Cycle-2 CI `[+0.7817, +2.1735]` favored `Shrinkage Exponential` / `LVCF` over the mechanistic stack; repaired `null` Cycle-3 delta (`-0.4460`).",
        "- **`BM-02` (`NO_MEANINGFUL_DIFFERENCE` -> `BASELINE_RETAINED`):** Flat `LVCF` beat `Shrinkage Exponential` (`+0.0431`) and tied `Hybrid Neural ODE` (`-0.0007`) on unseen Phase III CT trajectories.",
        "- **`BM-04` (`SUPERIORITY_DEMONSTRATED` -> `EXTERNAL_VALIDATION_PENDING`):** Clinical Age+Stage Cox was validated on internal 70/30 TCGA splits (whereas external ICGC tested transcriptomic signatures, which failed `-0.003` and stay retired), and Stage-only beat Age+Stage on `UCEC` (`0.7542` vs `0.7200`).",
        "- **`BM-06` (`SUPERIORITY_DEMONSTRATED` -> `NON_INFERIORITY_DEMONSTRATED`):** Bounded `N=20` reference-variant panel to deterministic rule conformance.",
        "- **`BM-09` (`GATED_EXPERIMENTAL`):** Preserved CellGemma bulk rejection (`r=0.367 < 0.4049`) and 41-compound Tahoe-100M overlap quarantine.",
        "- **`BM-10` (`SUPERIORITY_DEMONSTRATED` -> `EXTERNAL_VALIDATION_PENDING`):** Bounded RECIST 1.1 `5 mm` progression check (`73` prevented false PDs) to guideline rule conformance pending multi-scanner 3D CT segmentation validation.",
        "- **`BM-14` (`SUPERIORITY_DEMONSTRATED` -> `NON_INFERIORITY_DEMONSTRATED`):** Separated cryptographic replay tamper verification (`40/40`) from clinical AI superiority claims.",
        "- **Evidence Phase B Heuristics (`PERSEPHONE_PHASE_B=0`):** Preserved negative preregistered result (`+3.1` pts, 95% CI `[-8.2, +15.3]`); kept disabled by default.",
        "- **MOSAIC v2 Audit Corrections (Preserving Historical v1 untouched):** Restricted baseline-only ITT `AIPW ATE` strictly to verified Phase III `OAK` arms (`Study_4_Arm_1` Docetaxel `N=324` vs `Study_4_Arm_2` Atezolizumab `N=376`, `ATE=-0.04643`, Manski bounds `[-0.04935, -0.04627]`), removed `len>=5` survivorship bias + post-randomisation `dt1` + inner CATE leakage via fixed `[t0, 75d] -> [t_lm, 210d]` landmark (`N=674`, `AUROC 0.8597` vs early-kinetics specialist `0.8600`, proving early kinetics rather than mechanistic ODE drives discrimination while ODE slightly lowers `ECE=0.0273`), enforced `PatientSpecificCalibrated ==> Identifiable` (`Shaw=66.7%`) + training-fit split-conformal intervals (retaining `LVCF` on PSA/CT forecasting), separated AJCC stage from millimeter tumour burden, and reclassified `GDSC2` retrieval cleanly (`GDSC2_Assay_Response_Retrieval_Baseline`).",
        "- **Tahoe-100M Cellular Response Benchmark (`EXPERIMENTAL_CANCER_MODEL`):** Evaluated `Zo1SingleCellOperator` (`arXiv:2612.04139` Sec 4), `Ridge-ChemMoA`, `Mean-Shift`, `Official google/cellgemma-e4b` (`POTENTIALLY_TRAINING_EXPOSED_IN_TAHOE_100M`, `16` GPU-evaluated `A549` conditions), and `Frozen-Dev-Router-2Way` (`Dev=339`, untouched held-out `N=16`) using observed-row masking (zero `nan_to_num(nan=0.0)`) and inside-fold `>=85%` panels (`~15,077` genes): `Zo-1` won Unseen-MoA structure transfer (`Systema 0.2812` vs `Ridge 0.1613`, MoA-clustered `+0.1195`, `CI95 [0.0958, 0.1382]`) and beat `CellGemma-E4B` (`Pearson 0.3161` vs `0.0819`, paired `CI95 [0.1961, 0.2661]`), `Frozen-Dev-Router-2Way` reached `0.3239` (`+0.0078` vs `Zo-1`), while Unseen-Perturbation showed parity with Ridge (`-0.0051` Systema, `CI95 [-0.0143, 0.0044]`) and cross-cell-line zero-shot transfer remained limited (`0.0197–0.0879`).",
        "",
    ]
    (ROOT / "BENCHMARK_DECISIONS.md").write_text("\n".join(bd_lines) + "\n", encoding="utf-8")

    # 7. CLINICAL_REVIEW_FREEZE.md
    crf_lines = [
        "# PERSEPHONE Clinical-Review Freeze & Blinded Evaluation Contract (`Workstream O`)",
        "",
        "> [!WARNING]",
        "> **External Human Clinician Gate (`Item 15 / Workstream O`):** Technical engineering, multimodal validation, adversarial safety hardening, and scientific evidence reconciliation are **FROZEN** (`14/14` technical items complete). **Independent human clinician review (`>= 200` de-identified cases, `>= 2` board-certified medical oncologists + molecular pathologist + oncology pharmacist) has NOT YET BEEN EXECUTED and must NEVER be simulated or fabricated by AI.**",
        "",
        "## 1. Frozen Technical & Safety Configuration",
        "",
        "1. **Baseline Protected Commit:** `d4630eef42a0e4020cb467bdee094309457156c5` (`main`, `28/28` artifacts SHA-256 verified intact).",
        "2. **Evidence Branch:** `evidence/final-scientific-proof` (PERSEPHONE scientific-proof package).",
        "3. **Adversarial Safety & OS Boundaries Verified:**",
        "   - `PersephoneKernel.evaluate_authoritative_governance` enforces `DeterministicSafetyGate` on **both** explicit drug requests and blackboard-derived top candidate drugs (`resolved_drug`), with automatic HGVS/dict somatic & germline variant normalization.",
        "   - Uncalibrated ODE parameters (`model_params.json`), RL policies, and `CellGemma` (`BM-09`) are quarantined in `SANDBOX_SIMULATION_HYPOTHESIS` and cannot set or upgrade clinical governance verdicts.",
        "   - Missing labs (`eGFR`, `AST/ALT`, `ANC`, `platelets`, `QTc`), missing diagnosis, or missing trial-protocol measurements deterministically trigger `ABSTAIN` / `INDETERMINATE`.",
        "   - `EncryptedCaseStore` enforces AES-256-GCM encryption at rest (`case_id` AAD), recursive HIPAA Safe-Harbor identifier rejection (`name` in patient context, `birthDate`, `SSN`, email, phone, MRN), synthetic-case blocking, external key support (`PERSEPHONE_CASE_STORE_KEY` / `PERSEPHONE_MASTER_KEY_FILE`), and SHA-256 hash-chained audit logs (local research security prototype; see `SECURITY.md`).",
        "   - `SecurityTokenManager` enforces HMAC-SHA256 RBAC (`researcher`, `clinician_reviewer` case-scoped, `admin`).",
        "",
        "## 2. Independent Clinician Review Execution Protocol (`Workstream O`)",
        "",
        "- **Case Minimum:** `N >= 200` real, de-identified cases stratified across standard Tier I-A alterations (`50`), acquired/intrinsic resistance traps (`35`), ambiguous fusion-driver/VUS reports (`25`), organ dysfunction & CPIC safety traps (`35`), conflicting longitudinal multimodal trajectories (`30`), and rare-cancer abstentions (`25`).",
        "- **Blinded Specialist Panel:** `>= 2` independent board-certified medical oncologists, `>= 1` molecular genetic pathologist, and `>= 1` board-certified oncology pharmacist external to development, with signed blinding statements.",
        "- **Release Gate:** Scoring via `python scripts/score_clinician_benchmark.py` requires upper 95% Wilson bound on clinician-adjudicated harmful recommendations `< 1.0%` prior to any prospective clinical investigation.",
        "",
    ]
    (ROOT / "CLINICAL_REVIEW_FREEZE.md").write_text("\n".join(crf_lines) + "\n", encoding="utf-8")

    # 8. RELEASE_MANIFEST.json (hashes every key artifact in the repository)
    tracked_package_files = [
        "MASTER_EVIDENCE_REGISTER.md",
        "CLAIM_TO_EVIDENCE_MATRIX.md",
        "EXTERNAL_VALIDATION_REPORT.md",
        "DATA_PROVENANCE_AUDIT.md",
        "MODEL_CARD_REGISTER.md",
        "BENCHMARK_DECISIONS.md",
        "CLINICAL_REVIEW_FREEZE.md",
        "research/evidence_extensions/BASELINE_FREEZE_d4630ee.json",
        "research/evidence_extensions/AUDIT_12_BENCHMARKS.json",
        "research/evidence_extensions/AUDIT_12_BENCHMARKS.md",
        "research/evidence_extensions/master_evidence_portfolio.json",
        "research/preregistration/bm11_digital_pathology.md",
        "research/evidence_extensions/bm11_pathology/ANNOTATION_PROTOCOL.md",
        "research/evidence_extensions/bm11_pathology/image_dataset_manifest.json",
        "research/evidence_extensions/bm11_pathology/bm11_results.json",
        "research/evidence_extensions/bm11_pathology/BM11_EXTERNAL_VALIDATION_REPORT.md",
        "research/preregistration/bm13_trial_matching.md",
        "research/evidence_extensions/bm13_trials/ANNOTATION_GUIDELINES_AND_PROVENANCE.md",
        "research/evidence_extensions/bm13_trials/trial_benchmark_manifest.json",
        "research/evidence_extensions/bm13_trials/frozen_protocols.json",
        "research/evidence_extensions/bm13_trials/bm13_results.json",
        "research/evidence_extensions/bm13_trials/BM13_EXTERNAL_VALIDATION_REPORT.md",
        "research/evidence_extensions/live_trials/live_connector_eval_results.json",
        "research/evidence_extensions/live_trials/LIVE_CONNECTOR_EVALUATION_REPORT.md",
        "research/preregistration/mosaic_integrated_programme.md",
        "research/evidence_extensions/mosaic/mosaic_evaluation_results.json",
        "research/evidence_extensions/mosaic/MOSAIC_INTEGRATED_EVALUATION_REPORT.md",
        "research/preregistration/mosaic_v2_corrected.md",
        "research/evidence_extensions/mosaic_v2/mosaic_v2_corrected_results.json",
        "research/evidence_extensions/mosaic_v2/MOSAIC_V2_CORRECTED_REPORT.md",
        "research/preregistration/cellular_response_programme.md",
        "research/evidence_extensions/cellular_benchmark/cellular_response_results.json",
        "research/evidence_extensions/cellular_benchmark/CELLULAR_RESPONSE_BENCHMARK_REPORT.md",
        "research/evidence_extensions/cellular_benchmark/cellgemma_tahoe_predictions.jsonl",
        "datasets/reference/validated_outcome_coefficients.json",
        "datasets/reference/hpa_v25_oncology_ihc_extract.json",
    ]
    package_hashes = {rel: sha256_file(ROOT / rel) for rel in tracked_package_files}
    package_lf_hashes = {
        rel: hashlib.sha256((ROOT / rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for rel in tracked_package_files
    }
    baseline_lf_hashes = {
        rel: hashlib.sha256((ROOT / rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for rel in freeze["preserved_artifact_sha256"]
    }

    release_manifest = {
        "manifest_id": "PERSEPHONE-SCIENTIFIC-PROOF-RELEASE",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "protected_baseline_commit": "d4630eef42a0e4020cb467bdee094309457156c5",
        "evidence_branch": "evidence/final-scientific-proof",
        "guiding_principle": "Turn an overclaim into an advantage by producing stronger evidence — not by changing wording until a weak result sounds impressive.",
        "technical_completion_status": "14/14_COMPLETE",
        "external_clinician_review_status": "PENDING_INDEPENDENT_BOARD_CERTIFIED_SPECIALISTS_WORKSTREAM_O",
        "pinned_pretrained_models": {
            "pathology_foundation": {
                "model_id": "vinid/plip",
                "commit": "67ade53ddd32",
                "pretraining_tcga_overlap": 0,
            },
            "pathology_cnn_baseline": {
                "model_id": "torchvision.models.densenet121",
                "weights": "DenseNet121_Weights.IMAGENET1K_V1",
            },
            "clinical_entailment_nli": {
                "model_id": "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli",
                "revision": "6f5cf0a2b59cabb106aca4c287eed12e357e90eb",
            },
            "quarantined_single_cell_model": {
                "model_id": "google/cellgemma-e4b",
                "revision": "6212145e0131d3744171739ea5232afc6aaa7c76",
                "status": "GATED_EXPERIMENTAL_QUARANTINED",
            },
        },
        "classification_summary": cls_counts,
        "preserved_d4630ee_artifact_sha256": freeze["preserved_artifact_sha256"],
        "preserved_d4630ee_artifact_lf_sha256": baseline_lf_hashes,
        "evidence_package_sha256": package_hashes,
        "evidence_package_lf_sha256": package_lf_hashes,
        "reproduction_commands": {
            "fetch_bm11_data": "python scripts/fetch_bm11_pathology_data.py",
            "run_bm11_eval": "python scripts/run_bm11_pathology_evaluation.py",
            "fetch_bm13_data": "python scripts/fetch_bm13_trial_data.py",
            "run_bm13_eval": "python scripts/run_bm13_trial_evaluation.py",
            "eval_live_trials_connector": "python -u scripts/evaluate_live_trials_connector.py",
            "run_mosaic_integrated_eval": "python -u scripts/run_mosaic_integrated_evaluation.py",
            "run_mosaic_v2_corrected_eval": "python -u scripts/run_mosaic_v2_corrected_evaluation.py",
            "run_cellular_response_benchmark": "python -u scripts/run_cellular_response_benchmark.py",
            "audit_12_benchmarks": "python scripts/audit_remaining_12_benchmarks.py",
            "build_evidence_package": "python scripts/build_scientific_evidence_package.py",
            "python_test_suite": "python -m pytest backend/python/tests -q",
            "node_e2e_suite": "node tests/run-tests.js",
        },
    }
    (ROOT / "RELEASE_MANIFEST.json").write_text(json.dumps(release_manifest, indent=2) + "\n", encoding="utf-8")
    print("Successfully built and validated all 8 root Scientific Evidence Package artifacts + master_evidence_portfolio.json!")
    print("Classification Summary:", json.dumps(cls_counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
