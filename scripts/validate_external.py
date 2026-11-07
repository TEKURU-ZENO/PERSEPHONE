#!/usr/bin/env python3
"""
scripts/validate_external.py

Tests locked per-cancer specialists on cohorts from outside TCGA and writes the report. Run
scripts/train_cancer_specialists.py first. Every number in the report comes from this run.
"""

import argparse
import datetime
import json
import sys
from pathlib import Path

import joblib

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.tumor_intelligence.external_validation import (
    EXTERNAL_RULES,
    bridge_path,
    condense_cancer,
    external_status_path,
    fit_star_bridge,
    validate_external,
)
from backend.python.compute.tumor_intelligence.genomic_data import EXTERNAL_PROJECTS
from backend.python.compute.tumor_intelligence.trainer import git_commit

REPORT_PATH = ROOT_DIR / "research" / "results" / "external_validation_report.md"
METRICS_PATH = ROOT_DIR / "research" / "results" / "external_validation_metrics.json"
LOCKED_REPORT_PATH = ROOT_DIR / "research" / "results" / "external_validation_locked_v1_report.md"
LOCKED_METRICS_PATH = ROOT_DIR / "research" / "results" / "external_validation_locked_v1_metrics.json"
STATUS_NOTICE = ("The first run is the untouched test. After seeing it, genes that do not agree across RNA-seq pipelines were removed "
                 "and all models were retrained, so the second run is a sensitivity analysis, not an independent test.")


def _counts(results):
    cancers = results["cancers"]
    with_auroc = [r["tumor_vs_normal"] for r in cancers.values() if r["tumor_vs_normal"].get("auroc") is not None]
    outcomes = [r["outcome"] for r in cancers.values() if r["outcome"]["status"] == "tested"]
    in_use = [o for o in outcomes if o["adds_to_clinical_in_training"]]
    return {
        "tissue": f"{sum(bool(t['meets_criteria']) for t in with_auroc)} of {len(with_auroc)}",
        "type": f"{sum(r['type_check']['meets_criteria'] for r in cancers.values())} of {len(cancers)}",
        "outcome": f"{sum(o['replicated'] for o in outcomes)} of {len(outcomes)}",
        "in_use": f"{sum(o['replicated'] for o in in_use)} of {len(in_use)}",
    }


def comparison_lines(results, locked):
    now, first = _counts(results), _counts(locked)
    lines = [
        "## 0. Read This First: This Is a Second Analysis",
        "",
        f"The untouched test is in `{LOCKED_REPORT_PATH.name}`. A review of that run found near-silent genes, mostly small RNAs, that measure differently between pipelines and appeared to drive some misclassification. "
        "Those genes were then removed, using only agreement on TCGA samples held out from the bridges, and all models were retrained. "
        "The success criteria did not change, but the change was prompted by these same external cohorts, so any improvement below is not independent evidence. It needs a new cohort to confirm.",
        "",
        "| Criterion met | First run (untouched) | This run (after the change) |",
        "| :--- | :--- | :--- |",
        f"| Tumor vs normal | {first['tissue']} | {now['tissue']} |",
        f"| Cancer type check | {first['type']} | {now['type']} |",
        f"| Outcome replicated | {first['outcome']} | {now['outcome']} |",
        f"| Outcome replicated, genomic models in use | {first['in_use']} | {now['in_use']} |",
        "",
        "| Cancer | Correct top choice, first | Correct top choice, this run | Familiarity refused, first | Familiarity refused, this run | Normals called normal, first | Normals called normal, this run |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for code, r in sorted(results["cancers"].items()):
        before = locked["cancers"].get(code)
        if before:
            lines.append(f"| {code} | {_pct(before['type_check']['correct_top_choice'])} | {_pct(r['type_check']['correct_top_choice'])} | {_pct(before['familiarity_refused'])} | {_pct(r['familiarity_refused'])} | "
                         f"{_pct(before['tumor_vs_normal'].get('normal_called_normal'))} | {_pct(r['tumor_vs_normal'].get('normal_called_normal'))} |")
    return lines + [""]


def write_status(results, locked):
    cancers = {}
    for code, result in results["cancers"].items():
        cancers[code] = {"secondRun": condense_cancer(result)}
        if code in locked["cancers"]:
            cancers[code]["firstRun"] = condense_cancer(locked["cancers"][code])
    external_status_path().write_text(json.dumps({"notice": STATUS_NOTICE, "cancers": cancers}, indent=1), encoding="utf-8")


def _fmt(value, digits=3):
    return "-" if value is None else f"{value:.{digits}f}"


def _pct(value):
    return "-" if value is None else f"{value * 100:.1f}%"


def write_report(results, locked, args):
    cancers, criteria, quality = results["cancers"], results["criteria"], results["bridge_quality"]
    tissue_tested = {c: r["tumor_vs_normal"] for c, r in cancers.items() if r["tumor_vs_normal"]["status"] == "tested"}
    with_auroc = {c: t for c, t in tissue_tested.items() if t["auroc"] is not None}
    outcome_tested = {c: r["outcome"] for c, r in cancers.items() if r["outcome"]["status"] == "tested"}
    in_use = {c: o for c, o in outcome_tested.items() if o["adds_to_clinical_in_training"]}
    type_passed = [c for c, r in cancers.items() if r["type_check"]["meets_criteria"]]
    lines = [
        "# PERSEPHONE Per-Cancer Specialists: External Validation Report",
        "",
        f"- **Generated (UTC):** `{datetime.datetime.now(datetime.timezone.utc).isoformat()}`",
        f"- **Git commit:** `{git_commit()}` (working tree may contain uncommitted changes)",
        f"- **Command:** `python scripts/validate_external.py --seed {args.seed}`",
        "",
        "> Research use only. These models are not diagnostic devices or treatment recommendations.",
        "",
        *comparison_lines(results, locked),
        "## 1. Design",
        "",
        "In this run, models were fixed before scoring and external labels were used only to score results. See section 0 for why this is not an independent test.",
        "",
        "**Cohorts:** " + "; ".join(f"{project} ({EXTERNAL_PROJECTS[project]})" for project in EXTERNAL_RULES) + ".",
        "",
        f"**Pipeline bridge:** external data uses the GDC STAR pipeline, while the models use the older TCGA RSEM pipeline. A per-gene line was learned only from TCGA samples processed by both. "
        f"It converts {quality['genes_converted']} of {quality['genes_total']} genes, and on {quality['held_out_samples']} TCGA samples held out from the bridge, converted values correlate with the real ones at a median Spearman of {quality['held_out_median_spearman']:.3f} (5th percentile {quality['held_out_p05_spearman']:.3f}).",
        "",
        "**Success criteria, fixed in code before the first run:**",
        f"- Tumor vs normal: AUROC at least {criteria['tissue_min_auroc']}, at least {criteria['tissue_min_sensitivity'] * 100:.0f}% of tumors called tumor and at least {criteria['tissue_min_specificity'] * 100:.0f}% of normals called normal, using the thresholds locked in training.",
        f"- Cancer type check: at most {criteria['type_check_max_false_refusal'] * 100:.0f}% of a cancer's own samples refused.",
        f"- Outcome: {criteria['outcome_rule']}, with at least {criteria['outcome_min_events']} events.",
        "",
        "## 2. Summary",
        "",
        f"- Cancers with external data: **{len(cancers)}**, from {sum(r['n_samples'] for r in cancers.values())} samples. The other {33 - len(cancers)} of 33 have no external test here.",
        f"- Tumor vs normal, tested with enough normals: **{sum(bool(t['meets_criteria']) for t in with_auroc.values())} of {len(with_auroc)}** met all criteria ({', '.join(sorted(c for c, t in with_auroc.items() if t['meets_criteria'])) or 'none'}).",
        f"- Cancer type check: **{len(type_passed)} of {len(cancers)}** met the criterion.",
        f"- Outcome, genomic models beating clinical variables externally: **{sum(o['replicated'] for o in outcome_tested.values())} of {len(outcome_tested)}** ({', '.join(sorted(c for c, o in outcome_tested.items() if o['replicated'])) or 'none'}).",
        f"- Of the {len(in_use)} tested cancers where training put a genomic model in use ({', '.join(sorted(in_use)) or 'none'}), **{sum(o['replicated'] for o in in_use.values())}** replicated.",
        "",
        "## 3. Tumor vs Normal Tissue",
        "",
        "| Cancer | Tumors / normals | Training AUROC | External AUROC (95% CI) | Tumors called tumor | Normals called normal | Tumors called normal | Normals called tumor | Decided | Met criteria |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for code, t in sorted(tissue_tested.items()):
        ci = f" ({t['auroc_ci95'][0]:.3f}-{t['auroc_ci95'][1]:.3f})" if t["auroc_ci95"] else ""
        verdict = {True: "Yes", False: "No", None: "Not enough normals"}[t["meets_criteria"]]
        lines.append(f"| {code} | {t['n_tumor']} / {t['n_normal']} | {t['training_auroc']:.4f} | {_fmt(t['auroc'], 4)}{ci} | {_pct(t['tumor_called_tumor'])} | "
                     f"{_pct(t['normal_called_normal'])} | {_pct(t['tumor_called_normal'])} | {_pct(t['normal_called_tumor'])} | {_pct(t['decided_fraction'])} | {verdict} |")
    no_model = sorted(c for c, r in cancers.items() if r["tumor_vs_normal"]["status"] == "no_model")
    lines += ["", f"No trained model to test: {', '.join(no_model) or 'none'}.", "",
              "## 4. Outcome Risk", "",
              "Models were trained mostly on progression-free interval and tested on overall survival, the endpoint these cohorts report, with shorter follow-up. External mutation data was not used, so mutation features add nothing here. Expect lower values than in TCGA.", "",
              "| Cancer | Patients / events | Clinical inputs with data | Clinical C (95% CI) | Genomic C (95% CI) | Gain (95% CI) | Gain in TCGA | Genomic features | In use after training | Replicated |",
              "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
    for code, o in sorted(outcome_tested.items()):
        lines.append(f"| {code} | {o['n_patients']} / {o['n_events']} | {', '.join(o['clinical_variables_with_data'])} | {o['concordance_clinical']:.3f} ({o['clinical_ci95'][0]:.3f}-{o['clinical_ci95'][1]:.3f}) | "
                     f"{o['concordance_genomic']:.3f} ({o['genomic_ci95'][0]:.3f}-{o['genomic_ci95'][1]:.3f}) | {o['concordance_genomic'] - o['concordance_clinical']:+.3f} ({o['gain_ci95'][0]:+.3f}, {o['gain_ci95'][1]:+.3f}) | "
                     f"{o['training_gain']:+.3f} | {o['genomic_feature_set']} | {'Yes' if o['adds_to_clinical_in_training'] else 'No'} | {'Yes' if o['replicated'] else 'No'} |")
    skipped = [f"{c} ({r['outcome'].get('n_events', 0)} events)" for c, r in sorted(cancers.items()) if r["outcome"]["status"] == "too_few_events"]
    lines += ["", f"Too few events or no survival data: {', '.join(skipped) or 'none'}.", "",
              "## 5. Cancer Type Check and Familiarity Check", "",
              "Both checks can refuse a sample in the app. The results above score every sample regardless, so a refusal rate here means that share of real use would get no answer.", "",
              "| Cancer | Cohorts | Samples | Correct top choice | Own samples refused by type check | Refused by familiarity check | Most often confused with |",
              "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
    for code, r in sorted(cancers.items()):
        t = r["type_check"]
        confused = ", ".join(f"{k} ({v})" for k, v in t["most_confused_with"].items()) or "-"
        lines.append(f"| {code} | {', '.join(r['projects'])} | {r['n_samples']} | {_pct(t['correct_top_choice'])} | {_pct(t['own_samples_refused'])} | {_pct(r['familiarity_refused'])} | {confused} |")
    lines += ["", "## 6. Limitations", "",
              "1. **Coverage is partial.** Most cancer types have no external test here, so their results remain TCGA-only.",
              "2. **Different endpoints.** Training mostly used progression-free interval and testing uses overall survival, with a median follow-up of about two years in CPTAC-3. A failure to replicate may partly reflect this.",
              "3. **Different populations.** CGCI-HTMCP-CC comes from a Ugandan cohort with high HIV prevalence, and treatment differs from TCGA. BEAT-AML has no usable survival times in its public clinical file.",
              "4. **Diagnosis mapping is approximate.** Cancer types come from recorded site and diagnosis. Kidney renal cell carcinoma, NOS in CPTAC-3 is treated as clear cell.",
              "5. **The bridge is an approximation.** It removes average differences between pipelines, not sample-level or laboratory effects. It may understate what a study-specific correction could achieve, but it works on a single sample, as the app must.",
              "6. **CPTAC normals are tissue next to tumors.** This still does not show screening ability.",
              ""]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Test locked specialists on cohorts from outside TCGA.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--refit-bridge", action="store_true", help="Refit the bridge even if it already exists")
    args = parser.parse_args()
    progress = lambda message: print(message, flush=True)
    if args.refit_bridge or not bridge_path().is_file():
        fit_star_bridge(progress=progress, seed=args.seed)
    results = validate_external(progress=progress, seed=args.seed)
    locked = json.loads(LOCKED_METRICS_PATH.read_text(encoding="utf-8"))
    write_report(results, locked, args)
    write_status(results, locked)
    METRICS_PATH.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"Report written to {REPORT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
