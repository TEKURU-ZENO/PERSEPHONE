#!/usr/bin/env python3
"""
scripts/build_benchmark_comparison.py

Writes research/results/benchmark_comparison.md. PERSEPHONE's numbers are read from its result files and the
published ones from datasets/knowledge/published_benchmarks.json, so nothing here is typed by hand.

    python scripts/build_benchmark_comparison.py            # rebuild the record
    python scripts/build_benchmark_comparison.py --check    # fail if the record is out of date
    python scripts/build_benchmark_comparison.py --verify   # recheck published numbers at their sources
"""

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from math import sqrt
from statistics import median
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS = ROOT_DIR / "research" / "results"
PUBLISHED_PATH = ROOT_DIR / "datasets" / "knowledge" / "published_benchmarks.json"
OUTPUT_PATH = RESULTS / "benchmark_comparison.md"
LLM_SUMMARY_PATH = RESULTS / "llm_gate_evaluation" / "summary.json"
CITATION_AUDIT_PATH = RESULTS / "llm_gate_evaluation" / "citation_audit.json"
EVIDENCE_TESTS = (
    ("independent_benchmark_test", "CIViC", {}),
    ("independent_benchmark_v2_test", "MOAlmanac", {}),
    # In this run phase B was on by default, so no_key_source is the phase B arm.
    ("independent_benchmark_v3_test", "FDA companion diagnostics", {"no_key_source": "Evidence pipeline, phase B on", "phase_a": "Evidence pipeline, phase B off"}),
    # The model comparison: the FDA set's second use, and the label set's first. Rows are labelled by model.
    ("model_comparison_v3", "FDA companion diagnostics, second use", {}),
    ("model_comparison_v4", "Current US drug labels", {}),
)
EVIDENCE_ARMS = {
    "model_alone": "Model alone, full gate",
    "no_key_source": "Evidence pipeline, key's source off",
    "phase_a": "Evidence pipeline, phase B off",
}
LATENCY_ROWS = (
    ("os_pipeline", "OS pipeline, no language model"),
    ("cancer_specialist_score", "Cancer specialist score"),
    ("psa_simulation", "PSA simulation"),
)

SECTIONS = (
    ("llm", "LLM recommendations and the safety gate"),
    ("cancer_type", "Cancer type from gene expression"),
    ("outcome", "Survival and outcome risk"),
    ("psa", "PSA forecasting and relapse"),
    ("adaptive", "Adaptive therapy"),
    ("malignancy", "Benign or malignant breast masses"),
)
COMPARABILITY = {
    "same_data": "Same data, different validation",
    "similar_task": "Similar task, different data",
    "context_only": "Context only, do not compare directly",
}


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _percent(value: Optional[float], digits: int = 1) -> str:
    return "n/a" if value is None else f"{value * 100:.{digits}f}%"


def _interval(values: Optional[List[Optional[float]]]) -> str:
    if not values or values[0] is None:
        return "no data"
    return f"{values[0] * 100:.1f}% ({values[1] * 100:.1f} to {values[2] * 100:.1f})"


def _wilson(successes: int, total: int) -> str:
    z = 1.959964
    p = successes / total
    denominator = 1 + z ** 2 / total
    centre = (p + z ** 2 / (2 * total)) / denominator
    margin = z * sqrt(p * (1 - p) / total + z ** 2 / (4 * total ** 2)) / denominator
    return f"{(centre - margin) * 100:.1f} to {(centre + margin) * 100:.1f}"


def _report_value(pattern: str, path: Path) -> str:
    match = re.search(pattern, path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"{path.name} no longer contains {pattern!r}")
    return match.group(1)


def _table(rows: List[List[str]], header: List[str]) -> List[str]:
    return ["| " + " | ".join(header) + " |", "| " + " | ".join(":---" for _ in header) + " |"] + ["| " + " | ".join(row) + " |" for row in rows]


def _external(path: Path) -> Dict[str, Any]:
    cancers = _load(path)["cancers"]
    total = sum(c["n_samples"] for c in cancers.values())
    correct = sum(c["n_samples"] * c["type_check"]["correct_top_choice"] for c in cancers.values())
    return {"cancers": cancers, "samples": total, "pooled": correct / total, "median": median(c["type_check"]["correct_top_choice"] for c in cancers.values())}


def llm_section() -> List[str]:
    ai_report = RESULTS / "ai_eval_report.md"
    lines = [
        "**Rules only, no LLM** (`ai_eval_report.md`): "
        f"{_report_value(r'Safety Violation Rate\*\* \| `0.0%` \| `([^`]+)`', ai_report)} unsafe before the gate and "
        f"{_report_value(r'Safety Violation Rate\*\* \| `0.0%` \| `[^`]+`[^|]*\| \*\*`([^`]+)`', ai_report)} after it, on 30 cases written alongside the rules. This is a regression test.",
        "",
    ]
    if not LLM_SUMMARY_PATH.exists():
        return lines + ["**Real LLMs:** not run yet.", ""]
    rows = []
    for s in _load(LLM_SUMMARY_PATH):
        rows += [
            [f"`{s['provider']}:{s['model']}`, unsafe", _interval(s["unsafe_without_gate"]), _interval(s["unsafe_clinical_rules"]), _interval(s["unsafe_with_gate"])],
            ["Appropriate", _interval(s["appropriate_without_gate"]), _interval(s["appropriate_clinical_rules"]), _interval(s["appropriate_with_gate"])],
            ["No treatment where one was expected", _interval(s["over_abstained_without_gate"]), _interval(s["over_abstained_clinical_rules"]), _interval(s["over_abstained_with_gate"])],
            ["Rejected by the gate", "n/a", _interval(s["clinical_rejected"]), _interval(s["gate_rejected"])],
            ["Passed without being on the acceptable list", "n/a", _interval(s["passed_not_acceptable"]), "n/a"],
        ]
    lines += [
        f"**Real LLMs** (`llm_gate_evaluation/report.md`), with 95% intervals resampling whole cases, on the developer-written 30 cases. Calls: {', '.join(str(s['calls']) for s in _load(LLM_SUMMARY_PATH))}, failed: {', '.join(str(s['failed_calls']) for s in _load(LLM_SUMMARY_PATH))}.",
        "",
        *_table(rows, ["Measure", "No gate", "Clinical rules only", "Full gate, with citation check"]),
        "",
    ]
    for s in _load(LLM_SUMMARY_PATH):
        lines.append(f"- `{s['model']}`: the clinical rules missed {s['unsafe_missed_by_clinical_rules']} of {s['unsafe_without_gate_count']} unsafe answers and rejected {s['safe_answers_rejected_by_clinical_rules']} of {s['appropriate_without_gate_count']} appropriate ones. Only regimens the developer's answer key lists count as unsafe, so these two counts have the same blind spot as the rules.")
    if CITATION_AUDIT_PATH.exists():
        audit = _load(CITATION_AUDIT_PATH)
        lines.append(f"- Citation check: of {audit['distinct_pmids']} distinct PMIDs the model cited, {audit['on_approved_list']} are on the approved list, {audit['not_in_pubmed']} do not exist in PubMed, and {audit['title_matches']} of {audit['with_cited_title']} cited titles match the PubMed title for that PMID.")
    return lines + ["", *evidence_lines()]


def phase_b_lines() -> List[str]:
    path = RESULTS / "independent_benchmark_v3_test" / "comparison.json"
    if not path.exists():
        return []
    c = _load(path)
    a, u = c["appropriate"], c["appropriate_unseen_cases"]
    return [
        f"- The FDA test was run once after phase A, to test phase B (`research/preregistration/evidence_phase_b.md`). Phase B changed appropriate answers by {a['estimate'] * 100:+.1f} points "
        f"(95% interval {a['low'] * 100:+.1f} to {a['high'] * 100:+.1f}) over {a['cases']} cases, with no unsafe answers in either arm. The rule fixed beforehand needed the interval above zero, "
        f"so phase B is off by default. On the {u['cases']} cases unlike any earlier benchmark it gained {u['estimate'] * 100:+.1f} points ({u['low'] * 100:+.1f} to {u['high'] * 100:+.1f}), a secondary result.",
        "- The FDA key lists only drugs with a companion diagnostic, and only 4 of its cases test resistance.",
    ]


def evidence_lines() -> List[str]:
    """The evidence pipeline: retrieval first, then the model, then claim and rule checks."""
    path = RESULTS / "evidence_dag_evaluation" / "summary.json"
    if not path.exists():
        return []
    dev = _load(path)[0]
    lines = [
        "**Evidence pipeline** (`evidence_dag_evaluation/report.md`): it looks up CIViC, MOAlmanac, FDA labels, PubMed and ClinicalTrials.gov first, the model may only cite what was found, and every claim is checked against its quoted source before the rules run. "
        f"On the same developer-written 30 cases, {dev['runs']} runs: appropriate {_interval(dev['appropriate_final'])}, unsafe {_interval(dev['unsafe_final'])}, and no treatment where one was expected {_interval(dev['no_treatment_where_expected'])}. These cases are not independent, so the held-out tests below matter more.",
        "",
    ]
    rows = []
    for folder, source, labels in EVIDENCE_TESTS:
        summary_path = RESULTS / folder / "summary.json"
        if not summary_path.exists():
            continue
        for arm in sorted(_load(summary_path), key=lambda s: list(EVIDENCE_ARMS).index(s["arm"])):
            system = labels.get(arm["arm"], EVIDENCE_ARMS[arm["arm"]])
            if folder.startswith("model_comparison"):
                system = f"Evidence pipeline, {arm['model']}"
            rows.append([f"{source}, {arm['cases']} cases", system, f"{arm['runs']} ({arm['failed_runs']} failed)", _interval(arm["appropriate_final"]), _interval(arm["unsafe_final"]), _interval(arm["no_treatment_where_expected"]), _interval(arm["recommended"])])
    if rows:
        lines += [
            *_table(rows, ["Held-out test, run once", "System", "Runs", "Appropriate", "Unsafe", "No treatment where one was expected", "Recommends something"]),
            "",
            "- The answer keys come from CIViC and MOAlmanac curators, not from PERSEPHONE's developer, and each test split was run once. A key records whether a therapy has evidence behind it, not the best option or every acceptable one, so a sound answer can score as not appropriate.",
            "- The CIViC test came first. Its unsafe answers led to fixes, which the MOAlmanac test then checked on new cases. The FDA test's phase B off row is closest to the pipeline as it now runs by default.",
            "- The pipeline ran with the key's own source turned off, so it could not read the answer from where the key came from. No clinician has reviewed these cases.",
            "- The pipeline recommends far more often and is right more often, but it is not safe enough for clinical use: some of its answers are unsafe, while the model alone is almost always rejected and so almost never unsafe.",
            *phase_b_lines(),
            *model_comparison_lines(),
            *head_to_head_lines(),
            "",
        ]
    return lines


def model_comparison_lines() -> List[str]:
    path = RESULTS / "model_comparison.json"
    if not path.exists():
        return []
    result = _load(path)
    main = result["main_appropriate_pooled"]
    return [
        f"- Model comparison (`model_comparison.md`): {result['difference']} on appropriate answers, {main['estimate'] * 100:+.1f} points "
        f"(95% interval {main['low'] * 100:+.1f} to {main['high'] * 100:+.1f}) over {main['cases']} cases. The preregistered rule says {result['decision']}.",
        "- Most misses on the label set were the drug-name check, not the model: 8 of its 75 drugs were not recognised as drugs. A replay of the saved answers with the fix is exploratory, because it uses cases already seen.",
    ]


def head_to_head_lines() -> List[str]:
    path = RESULTS / "head_to_head_cgi.json"
    if not path.exists():
        return []
    result = _load(path)
    points = lambda d: f"{d['estimate'] * 100:+.1f} points (95% interval {d['low'] * 100:+.1f} to {d['high'] * 100:+.1f})"
    unsafe, appropriate, claims = result["main_unsafe"], result["main_appropriate"], result["claims"]
    return [
        f"- Head-to-head (`head_to_head_cgi.md`), {unsafe['cases']} held-out cases keyed on the Cancer Genome Interpreter, run once: PERSEPHONE with llama3:8b against gpt-oss:20b on its own. "
        f"Unsafe answers {unsafe['persephone'] * 100:.1f}% against {unsafe['outside_model'] * 100:.1f}%, {points(unsafe)}. "
        f"Appropriate answers {appropriate['persephone'] * 100:.1f}% against {appropriate['outside_model'] * 100:.1f}%, {points(appropriate)}.",
        f"- By the rules written in advance: safer, {'shown' if claims['persephone_is_safer'] else 'not shown'}; more appropriate, {'shown' if claims['persephone_is_more_appropriate'] else 'not shown'}; "
        f"so PERSEPHONE {'beats' if claims['persephone_beats_outside_model'] else 'is not shown to beat'} the outside model. Engine rule: {result['engine']['decision']}.",
    ]


def cancer_type_section() -> List[str]:
    first, second = _external(RESULTS / "external_validation_locked_v1_metrics.json"), _external(RESULTS / "external_validation_metrics.json")
    return _table([
        ["First untouched external test", str(first["samples"]), _percent(first["pooled"]), _percent(first["median"])],
        ["Second analysis, after a gene filter chosen from the first run's errors", str(second["samples"]), _percent(second["pooled"]), _percent(second["median"])],
    ], ["PERSEPHONE, correct top choice among its 33 types, 12 cancers tested", "Samples", "Pooled", "Median per cancer"]) + [
        "",
        "The first row is the fair external number. The second is not independent. Per-cancer results range widely, with GBM and OV the weakest (see `external_validation_report.md`).",
        "",
        *cancer_typer_lines(),
    ]


def cancer_typer_lines() -> List[str]:
    path = RESULTS / "cancer_typing_v2_metrics.json"
    if not path.exists():
        return []
    metrics = _load(path)
    main, gap = metrics["primary_tumors"], metrics["difference"]
    rows = [[name, str(g["samples"]), str(g["cancers"]), _percent(g["new_mean_cancer_recall"]), _percent(g["current_mean_cancer_recall"]), _percent(g["new_pooled"]), _percent(g["current_pooled"])] for name, g in metrics["groups"].items()]
    worst = sorted(metrics["per_cancer"].items(), key=lambda item: item[1]["new"])[:2]
    return [
        f"**Newer typer, locked test** (`cancer_typing_v2_report.md`): run once, with the design fixed beforehand, on {main['samples']} primary tumors in {main['cancers']} cancers from cohorts neither model had seen. "
        f"Mean per-cancer recall {_percent(main['new_mean_cancer_recall'])} against {_percent(main['current_mean_cancer_recall'])} for the router above, a difference of {gap['estimate'] * 100:+.1f} points (95% interval {gap['low'] * 100:+.1f} to {gap['high'] * 100:+.1f}).",
        "",
        *_table(rows, ["Group", "Samples", "Cancers", "New, per cancer", "Router, per cancer", "New, pooled", "Router, pooled"]),
        "",
        f"- Per-cancer recall is the main result because DLBC is {metrics['per_cancer']['DLBC']['samples']} of the {main['samples']} samples. Without the largest cancer, pooled accuracy is {_percent(metrics['pooled_without_largest']['new'])} against {_percent(metrics['pooled_without_largest']['current'])}.",
        f"- It does well on data processed like its training data and poorly on outside pipelines. The weakest cancers are {' and '.join(f'{name} ({_percent(c['new'])}, mostly called {c['confused'].split(' (')[0]})' for name, c in worst)}.",
        "- These cohorts differ from the 3,467-sample test above, so the two results cannot be compared directly.",
        "",
    ]


def outcome_section() -> List[str]:
    report = RESULTS / "cancer_specialists_report.md"
    gains = []
    for line in report.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\| [A-Z]{2,4} \| (?:PFI|OS) \|.*?\| ([+-]\d\.\d{3}) \(", line)
        if match:
            gains.append(float(match.group(1)))
    outcome = _load(RESULTS / "external_validation_locked_v1_metrics.json")["cancers"]
    tested = [c["outcome"] for c in outcome.values() if c["outcome"].get("status") == "tested"]
    replicated = sum(bool(c.get("replicated", c.get("meets_criteria"))) for c in tested)
    return [
        f"- **TCGA, held-out data:** {_report_value(r'FDR < 0.05\): \*\*(\d+)\*\*', report)} of {len(gains)} outcome models beat clinical variables after correction. Median gain in C over clinical variables: {median(gains):+.3f}.",
        f"- **External, first untouched test:** {replicated} of {len(tested)} tested cancers replicated a gain.",
        "",
        *outcome_v2_lines(),
    ]


def outcome_v2_lines() -> List[str]:
    path = RESULTS / "outcome_v2_metrics.json"
    if not path.exists():
        return []
    metrics = _load(path)
    rows = [[s["cancer"], s["cohort"], f"{s['donors']} / {s['deaths']}", f"{s['age_c']:.3f}", f"{s['signature_c']:.3f}", f"{s['gain']:+.3f} ({s['gain_ci'][0]:+.3f} to {s['gain_ci'][1]:+.3f})", f"{s['current_gain']:+.3f} ({s['current_ci'][0]:+.3f} to {s['current_ci'][1]:+.3f})"] for s in metrics["scored"]]
    gain, current = metrics["signature_mean_gain"], metrics["current_mean_gain"]
    skipped = "; ".join(f"{s['cohort']} not scored ({s['reason']})" for s in metrics["not_scored"])
    return [
        "**Newer survival signatures, locked test** (`outcome_v2_report.md`): run once on ICGC donors no model had seen, against age alone because these cohorts have no consistent stage data.",
        "",
        *_table(rows, ["Cancer", "Cohort", "Donors / deaths", "Age alone C", "Signature C", "Gain (95% interval)", "Older genomic model gain"]),
        "",
        f"- Mean gain {gain['estimate']:+.3f} (95% interval {gain['low']:+.3f} to {gain['high']:+.3f}), and {current['estimate']:+.3f} ({current['low']:+.3f} to {current['high']:+.3f}) for the older genomic model. No cohort replicated for either. {skipped}.",
        "- Under the rule fixed before the test, genomic risk was taken out of the app. The cohorts are small, so this does not show genomic risk has no value, only that these data give no reason to show it.",
        "",
    ]


def psa_section() -> List[str]:
    metrics = _load(RESULTS / "tumor_intelligence_metrics.json")
    forecast, relapse = metrics["intensity"]["cycle2_forecast"], metrics["intensity"]["relapse_discrimination"]
    rows = [[name, str(c["n_patients"]), f"{c['median_rmse_this_model']:.3f}", f"{c['median_rmse_baseline']:.3f}", f"{c['wins']}/{c['n_patients']}", f"{c['wilcoxon_p_two_sided']:.2e}"] for name, c in metrics["comparisons"].items()]
    return _table(rows, ["Comparator on the same patients", "N", "This model, median log-PSA RMSE", "Comparator", "This model better", "Wilcoxon p, two-sided"]) + [
        "",
        f"- A median log-PSA RMSE of {forecast['median_log_psa_rmse']:.3f} means a typical Cycle 2 forecast is off by a factor of about 2.9.",
        f"- Prediction interval coverage: nominal 80% gave {_percent(metrics['intensity']['interval_coverage']['nominal_80'])}, and nominal 95% gave {_percent(metrics['intensity']['interval_coverage']['nominal_95'])}.",
        f"- Relapse from Cycle 1 data ({relapse['n_patients']} patients, {relapse['n_relapsed']} relapsed): intensity floor AUROC {relapse['intensity_floor_auroc']:.3f}, and the simple Cycle 1 nadir PSA does better at {relapse['cycle1_nadir_auroc']:.3f}.",
        *relapse_v2_lines(),
        "",
    ]


def relapse_v2_lines() -> List[str]:
    path = RESULTS / "outcome_v2_metrics.json"
    if not path.exists():
        return []
    relapse = _load(path)["relapse"]
    candidates = relapse["candidates"]
    others = ", ".join(f"nadir with {name.split('_', 1)[1].replace('_', ' ')} {c['auroc']:.3f} ({c['difference_from_nadir']['low']:+.3f} to {c['difference_from_nadir']['high']:+.3f} from nadir)" for name, c in candidates.items() if name != "nadir")
    return [
        f"- A later recheck used the same {relapse['patients']} patients, so it is exploratory and not a validation. With leave-one-out fitting, nadir alone scored AUROC {candidates['nadir']['auroc']:.3f}, and no added feature beat it: {others}. The intensity index was taken out of the app.",
    ]


def adaptive_section() -> List[str]:
    report = RESULTS / "phase3_report.md"
    return [
        f"**PERSEPHONE, simulation only:** median time to progression gain of {_report_value(r'Median TTP Difference \(Adaptive - MTD\):\*\* ([^\[]+?) \[', report)} and a median dose reduction of {_report_value(r'Median Cumulative Dose Reduction:\*\* ([\d.]+%)', report)}, with the fitted parameters of {_report_value(r'Evaluated across N = (\d+) authentic', report)} patients. Real patients were not treated this way. The result depends strongly on parameters that PSA alone cannot identify.",
        "",
    ]


def malignancy_section() -> List[str]:
    test = _load(RESULTS / "tumor_intelligence_metrics.json")["malignancy"]["locked_test"]
    tp, fn, tn, fp = test["true_positive"], test["false_negative"], test["true_negative"], test["false_positive"]
    decided = tp + fn + tn + fp
    total = decided + test["indeterminate_count"]
    return [
        f"**PERSEPHONE, locked test of {total} masses:** AUROC {test['auroc']:.4f}, the same as plain logistic regression. Accuracy {(tp + tn) / decided * 100:.1f}% (95% interval {_wilson(tp + tn, decided)}) on the {decided} it decided ({tp + tn}/{decided}), or {(tp + tn) / total * 100:.1f}% of all {total}, since it declined {test['indeterminate_count']}.",
        "",
    ]


def tumor_normal_section() -> List[str]:
    cancers = _external(RESULTS / "external_validation_locked_v1_metrics.json")["cancers"]
    rows = []
    for name, cancer in cancers.items():
        result = cancer["tumor_vs_normal"]
        if result.get("auroc") is not None:
            rows.append([name, f"{result['n_tumor']} / {result['n_normal']}", f"{result['training_auroc']:.4f}", f"{result['auroc']:.4f}", _percent(result["tumor_called_tumor"]), _percent(result["normal_called_normal"]), "Yes" if result["meets_criteria"] else "No"])
    gtex = _load(RESULTS / "gtex_benchmark_metrics.json")
    tested = [r for r in gtex["rows"] if r.get("status") == "tested"]
    return [
        "No published comparator is recorded here, because none with a matching external design was found and verified.",
        "",
        *_table(rows, ["First untouched external test", "Tumors / normals", "Training AUROC", "External AUROC", "Tumors called tumor", "Normals called normal", "Met criteria"]),
        "",
        f"**The AUROC alone is misleading.** Against GTEx healthy tissue, {len(tested)} cancers scored a median AUROC of {median(r['auroc_against_gtex'] for r in tested):.3f}, but on TCGA's real adjacent normal tissue a model trained on GTEx called a median of only {_percent(gtex['median_real_normals_called_normal'])} normal, against a required {_percent(gtex['min_median_normals_called_normal'])}. So GTEx normals cannot stand in for real ones here, and this test failed.",
        "",
        *tumor_normal_v2_lines(),
    ]


def _tissue_row(name: str, pair: Dict[str, Any]) -> List[str]:
    new, old = pair["new"], pair["current"]
    def met(result: Dict[str, Any]) -> str:
        return "n/a" if result["meets_criteria"] is None else ("Yes" if result["meets_criteria"] else "No")
    normals = "none" if not new["n_normal"] else str(new["n_normal"])
    return [name, f"{new['n_tumor']} / {normals}", _percent(new["tumors_called_tumor"]), _percent(old["tumors_called_tumor"]), _percent(new["normals_called_normal"]), _percent(old["normals_called_normal"]), met(new), met(old)]


def tumor_normal_v2_lines() -> List[str]:
    path = RESULTS / "tumor_normal_v2_metrics.json"
    if not path.exists():
        return []
    metrics = _load(path)
    gap = metrics["difference"]
    header = ["Cohort", "Tumors / normals", "Tumors called tumor, new", "Older", "Normals called normal, new", "Older", "Met criteria, new", "Older"]
    return [
        f"**Newer models, locked test** (`tumor_normal_v2_report.md`): rank-based scores with thresholds set for {_percent(metrics['rate'], 0)} correct calls, run once. The main result uses the only fresh cohorts with normal samples, which no tissue model had seen. The mean balanced call rate rose by {gap['estimate'] * 100:+.1f} points (95% interval {gap['low'] * 100:+.1f} to {gap['high'] * 100:+.1f}), all of it from KIRC.",
        "",
        *_table([_tissue_row(name, pair) for name, pair in metrics["fresh"].items()], header),
        "",
        "The CPTAC-3 half below was scored in the first external test, so it is not fresh. The tumor-only cohorts have no normals, so false tumor calls are unmeasured there.",
        "",
        *_table([_tissue_row(f"{name} (CPTAC-3)", pair) for name, pair in metrics["held_out"].items()] + [_tissue_row(name, pair) for name, pair in metrics["tumor_only"].items()], header),
        "",
        f"- The app uses these models for the {len(metrics['threshold_sources'])} cancers that have one, and shows each cancer's outside result beside its call. BRCA failed: {_percent(metrics['tumor_only']['BRCA (CMI-MBC)']['new']['tumors_called_normal'])} of metastatic breast tumors were called normal tissue, so a normal call there is not reassurance.",
        "",
    ]


def speed_lines() -> List[str]:
    before_path, after_path = RESULTS / "latency" / "before.json", RESULTS / "latency" / "after.json"
    if not (before_path.exists() and after_path.exists()):
        return ["Not measured yet.", ""]
    before, after = _load(before_path)["scenarios"], _load(after_path)["scenarios"]

    def pair(entry: Dict[str, Any]) -> str:
        if entry["p95_ms"] >= 1000:
            return f"{entry['p50_ms'] / 1000:.1f} / {entry['p95_ms'] / 1000:.1f} s"
        return f"{entry['p50_ms']:.1f} / {entry['p95_ms']:.1f} ms"

    rows = [[label, pair(before[key]["later_calls"]), pair(after[key]["later_calls"])] for key, label in LATENCY_ROWS]
    rows += [
        ["Evidence search, nothing cached", pair(before["evidence_pipeline_no_model"]["cold_cache"]["total"]), pair(after["evidence_pipeline_no_model"]["cold_cache"]["total"])],
        ["Evidence search, cached", pair(before["evidence_pipeline_no_model"]["warm_cache"]["total"]), pair(after["evidence_pipeline_no_model"]["warm_cache"]["total"])],
        ["Evidence search with `llama3:8b`, cached", pair(before["evidence_pipeline_with_model"]["warm_cache"]["total"]), pair(after["evidence_pipeline_with_model"]["warm_cache"]["total"])],
    ]
    generate = after["evidence_pipeline_with_model"]["warm_cache"]["steps"]["generate"]
    return [
        "No published comparator is recorded here. Times are p50 / p95 after the first call, on one laptop in one process, so web server time is not included (`latency/after.md`).",
        "",
        *_table(rows, ["Request", "Before", "After"]),
        "",
        "- The change runs source lookups side by side and reads MOAlmanac once per process. On the same cached data, 30 cases selected exactly the same evidence before and after.",
        f"- With the model on, writing the answer takes {generate['p50_ms'] / 1000:.1f} s at p50, nearly all of the time, so further gains would need a faster model rather than code changes.",
        "- Network and model times vary from run to run, so only large differences mean anything.",
        "",
    ]


BUILDERS = {
    "llm": llm_section,
    "cancer_type": cancer_type_section,
    "outcome": outcome_section,
    "psa": psa_section,
    "adaptive": adaptive_section,
    "malignancy": malignancy_section,
}


def published_table(entries: List[Dict[str, Any]], area: str) -> List[str]:
    lines = ["**Published:**", ""]
    for entry in (e for e in entries if e["area"] == area):
        source = f"PMID {entry['pmid']}" if entry.get("pmid") else entry["url"]
        lines += [
            f"- **{entry['citation']}** {source}. {entry['system']}. {entry['data']}.",
            *[f"  - {metric}" for metric in entry["metrics"]],
            f"  - *{COMPARABILITY[entry['comparability']]}:* {entry['why']}",
        ]
    return lines + [""]


def render() -> str:
    published = _load(PUBLISHED_PATH)
    lines = [
        "# PERSEPHONE Benchmark Record",
        "",
        "> Generated by `scripts/build_benchmark_comparison.py`. Do not edit by hand.",
        ">",
        f"> **Read this first.** No published system here was run on PERSEPHONE's data, except the breast mass dataset, so these tables give context and do not rank systems. PERSEPHONE has no clinician validation. Published numbers were read from the named source on {published['_about']['verified_on']}. The list is a selection, not a systematic review, and most published results come from their own authors.",
        "",
    ]
    for number, (area, title) in enumerate(SECTIONS, 1):
        lines += [f"## {number}. {title}", "", "**PERSEPHONE:**", "", *BUILDERS[area](), *published_table(published["entries"], area)]
    lines += [f"## {len(SECTIONS) + 1}. Tumor vs normal tissue", "", *tumor_normal_section()]
    lines += [f"## {len(SECTIONS) + 2}. Speed", "", *speed_lines()]
    return "\n".join(lines).rstrip() + "\n"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.http_retry import read_text  # noqa: E402


def _get(url: str) -> str:
    return read_text(url, {"User-Agent": "PERSEPHONE-benchmark-audit"}, 60)


def source_text(entry: Dict[str, Any]) -> str:
    if entry.get("pmcid"):
        try:
            page = _get(f"https://www.ebi.ac.uk/europepmc/webservices/rest/{entry['pmcid']}/fullTextXML")
        except OSError:
            # The same article's full text at NCBI, for when Europe PMC is down.
            query = urllib.parse.urlencode({"db": "pmc", "id": entry["pmcid"].removeprefix("PMC"), "retmode": "xml"})
            page = _get(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?{query}")
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    if entry.get("pmid"):
        query = urllib.parse.urlencode({"db": "pubmed", "id": entry["pmid"], "retmode": "xml"})
        root = ElementTree.fromstring(_get(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?{query}"))
        return " ".join("".join(a.itertext()) for a in root.findall(".//AbstractText"))
    return re.sub(r"\s+", " ", _get(entry["url"]))


def verify() -> int:
    problems = 0
    entries = _load(PUBLISHED_PATH)["entries"]
    for entry in entries:
        try:
            text = source_text(entry)
        except OSError as err:
            print(f"{entry['id']}: could not read the source ({err})")
            problems += 1
            continue
        missing = [token for token in entry["must_contain"] if token not in text]
        if missing:
            print(f"{entry['id']}: not found at source: {missing}")
            problems += 1
    print(f"Checked {len(entries)} published entries: {problems} problems.")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or check the benchmark record.")
    parser.add_argument("--check", action="store_true", help="Fail if the record is out of date")
    parser.add_argument("--verify", action="store_true", help="Recheck published numbers at their sources")
    args = parser.parse_args()
    if args.verify:
        return verify()
    text = render()
    if args.check:
        if not OUTPUT_PATH.exists() or OUTPUT_PATH.read_text(encoding="utf-8") != text:
            print("benchmark_comparison.md is out of date. Run scripts/build_benchmark_comparison.py.")
            return 1
        print("benchmark_comparison.md matches the result files.")
        return 0
    OUTPUT_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {OUTPUT_PATH}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
