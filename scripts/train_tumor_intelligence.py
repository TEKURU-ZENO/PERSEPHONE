#!/usr/bin/env python3
"""
scripts/train_tumor_intelligence.py

Fetches data, trains the Tumor Intelligence models, compares the intensity model against the
Lotka-Volterra Cycle 1 -> Cycle 2 benchmark on the same patients, and writes the research report.

Every number in the report comes from this run.
"""

import argparse
import datetime
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.clinical_validation.calibration.benchmark_ias import benchmark_patient_cycle2
from backend.python.compute.clinical_validation.calibration.ias_loader import load_ias_patient_from_file
from backend.python.compute.tumor_intelligence.datasets import WDBC, ensure_ias_dataset
from backend.python.compute.tumor_intelligence.trainer import compare_to_baseline, train_intensity, train_malignancy

REPORT_PATH = ROOT_DIR / "research" / "results" / "tumor_intelligence_report.md"
METRICS_PATH = ROOT_DIR / "research" / "results" / "tumor_intelligence_metrics.json"


def _benchmark_one(args):
    path, cohort, restarts, seed = args
    patient = load_ias_patient_from_file(path, cohort)
    try:
        result = benchmark_patient_cycle2(patient, n_restarts=restarts, random_seed=seed)
    except Exception:
        return None
    if result is None:
        return None
    return f"{cohort}/{Path(path).stem.replace('patient', '')}", {k: v.log_psa_rmse for k, v in result.models.items()}


def run_lv_baselines(restarts, seed, workers):
    directory = ensure_ias_dataset()
    jobs = [(str(p), cohort, restarts, seed) for cohort in ("Bruchovsky_et_al", "Shaw_et_al")
            for p in sorted((directory / cohort).glob("*.txt"))]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = [r for r in pool.map(_benchmark_one, jobs) if r]
    return dict(rows)


def write_report(intensity, malignancy, comparisons, args):
    ev = intensity["evaluation"]
    fc, cov, rel, tr = ev["cycle2_forecast"], ev["interval_coverage"], ev["relapse_discrimination"], ev["tracking"]
    test = malignancy["locked_test"]
    lines = [
        "# PERSEPHONE Tumor Intelligence Layer: Validation Report",
        "",
        f"- **Generated (UTC):** `{datetime.datetime.now(datetime.timezone.utc).isoformat()}`",
        f"- **Git commit:** `{intensity['git_commit']}` (working tree may contain uncommitted changes)",
        f"- **Command:** `python scripts/train_tumor_intelligence.py --restarts {args.restarts} --seed {args.seed}`",
        f"- **Random seed:** `{args.seed}`",
        "",
        "> Research use only. Neither model is a diagnostic device or a treatment recommendation.",
        "",
        "## 1. Patient Intensity Simulator",
        "",
        "A hierarchical log-kinetic model of PSA with a cumulative resistance drift. Scope: prostate cancer on "
        "intermittent androgen suppression. PSA is a biomarker of activity, not tumor size.",
        "",
        "All results use 5-fold patient-level cross-validation: a test patient contributes nothing to the "
        "population model, and only that patient's Cycle 1 is used to personalize the Cycle 2 forecast.",
        "",
        "### Cycle 1 to Cycle 2 forecast (log-PSA RMSE, paired on the same patients)",
        "",
        "| Comparator | N | This model (median) | Comparator (median) | This model better | Wilcoxon p (two-sided) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for name, c in comparisons.items():
        lines.append(f"| {name} | {c['n_patients']} | {c['median_rmse_this_model']:.3f} | "
                     f"{c['median_rmse_baseline']:.3f} | {c['wins']}/{c['n_patients']} | {c['wilcoxon_p_two_sided']:.2e} |")
    lines += [
        "",
        f"Across all {fc['n_patients']} patients this model could score (the table uses only those also scored by the "
        f"comparator), median log-PSA RMSE is {fc['median_log_psa_rmse']:.3f} [IQR {fc['iqr_log_psa_rmse'][0]:.3f}, "
        f"{fc['iqr_log_psa_rmse'][1]:.3f}], so a typical forecast is off by a factor of about "
        f"{2.718281828 ** fc['median_log_psa_rmse']:.1f}.",
        "",
        "### Prediction interval coverage (held-out patients)",
        "",
        f"- Nominal 80%: observed {cov['nominal_80'] * 100:.1f}%",
        f"- Nominal 95%: observed {cov['nominal_95'] * 100:.1f}%",
        "",
        "### Tracking: refit as visits arrive (log-PSA error across all forecasts)",
        "",
        "| Horizon | Forecasts | Model RMSE | Last-observation RMSE | Model median error | Last-observation median error |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for label, key in (("Next visit", "next_visit"), ("About 6 months", "six_month")):
        t = tr[key]
        lines.append(f"| {label} | {t['n_forecasts']} | {t['model_rmse']:.3f} | {t['last_observation_rmse']:.3f} | "
                     f"{t['model_median_abs_error']:.3f} | {t['last_observation_median_abs_error']:.3f} |")
    lines += [
        "",
        "### Does the intensity score relate to relapse? (dataset's own labels, Cycle 1 data only)",
        "",
        f"- Patients: {rel['n_patients']} ({rel['n_relapsed']} relapsed)",
        f"- Intensity floor AUROC: {rel['intensity_floor_auroc']:.3f} (95% CI {rel['intensity_floor_auroc_ci95'][0]:.2f}-"
        f"{rel['intensity_floor_auroc_ci95'][1]:.2f})",
        f"- Cycle 1 nadir PSA AUROC: {rel['cycle1_nadir_auroc']:.3f} (95% CI {rel['cycle1_nadir_auroc_ci95'][0]:.2f}-"
        f"{rel['cycle1_nadir_auroc_ci95'][1]:.2f})",
        "",
        "## 2. Malignancy Classifier",
        "",
        f"Dataset: {WDBC.description} {WDBC.citation}",
        "",
        "Scope: breast masses described by these fine-needle-aspirate features only. It does not detect other "
        "cancers and cannot assess a patient without these measurements.",
        "",
        f"Selected by cross-validation on the development set: `{malignancy['selected_model']}` "
        f"({'recalibrated' if malignancy['recalibrated'] else 'no recalibration'}). "
        f"Locked test set: {malignancy['n_locked_test']} masses ({malignancy['n_locked_test_malignant']} malignant), "
        "unused for selection, calibration or thresholds.",
        "",
        "| Metric | Result |",
        "| :--- | :--- |",
        f"| AUROC | {test['auroc']:.4f} (95% CI {test['auroc_ci95'][0]:.3f}-{test['auroc_ci95'][1]:.3f}) |",
        f"| Baseline logistic regression AUROC | {test['baseline_logistic_auroc']:.4f} |",
        f"| Brier score | {test['brier']:.4f} (baseline {test['baseline_logistic_brier']:.4f}) |",
        f"| Expected calibration error | {test['ece']:.4f} |",
        f"| Decided (not INDETERMINATE) | {test['decided_fraction'] * 100:.1f}% ({test['indeterminate_count']} indeterminate) |",
        f"| Missed malignancies among decided | {test['false_negative']} |",
        f"| False malignant calls among decided | {test['false_positive']} |",
        "",
        "## 3. Limitations",
        "",
        "1. **No external validation.** Both models are evaluated within one dataset each. Independent cohorts are required before any accuracy claim generalizes.",
        "2. **Different populations.** The simulator covers prostate cancer and the classifier covers breast masses, so no single patient is served by both today.",
        "3. **Scenarios are not causal.** The simulator learned from observed intermittent schedules. Projections under other schedules are not evidence that one schedule is better.",
        "4. **The Wisconsin dataset is small and easy.** High scores on it are well known and do not show readiness for clinical use.",
        "5. **Model design used this cohort.** The kinetic structure was chosen while looking at these patients' results, which can make held-out results somewhat optimistic.",
        "6. **The intensity index is descriptive.** Compare its relapse AUROC with Cycle 1 nadir above before treating it as a risk score.",
        "7. **Classifier revised after a first look.** The recalibration rule was added after seeing that the first version's locked-test Brier score was worse than baseline, so this test set is no longer fully untouched.",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Train and validate the Tumor Intelligence layer.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--restarts", type=int, default=10, help="Multi-start restarts for the LV baseline")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    malignancy = train_malignancy(seed=args.seed, progress=print)
    intensity = train_intensity(seed=args.seed, progress=print)
    print("Running Lotka-Volterra and baseline forecasts on the same patients")
    baselines = run_lv_baselines(args.restarts, args.seed, args.workers)
    per_patient = intensity["evaluation"]["per_patient"]
    comparisons = {}
    for name in ("Lotka-Volterra", "Single Exponential", "LVCF", "Linear Extrapolation"):
        comparisons[name] = compare_to_baseline(per_patient, {k: v[name] for k, v in baselines.items()})
    write_report(intensity, malignancy, comparisons, args)
    METRICS_PATH.write_text(json.dumps({"intensity": intensity["evaluation"], "malignancy": malignancy,
                                        "comparisons": comparisons}, indent=1), encoding="utf-8")
    print(f"Report written to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
