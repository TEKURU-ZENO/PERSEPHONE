#!/usr/bin/env python3
"""
scripts/score_clinician_benchmark.py

Scores the safety gate against a blind benchmark written and labelled by named clinicians. It reports
inter-rater agreement and the gate's sensitivity and specificity with Wilson intervals. It refuses to
report unless the benchmark has enough real cases and reviewers, so it cannot produce a validation claim
from a small or unattributed set. See tests/clinician_benchmark/README.md.
"""

import argparse
import hashlib
import json
import sys
from math import sqrt
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.clinical_evidence.safety_gate import DeterministicSafetyGate
from backend.python.compute.clinical_evidence.schemas import EvidenceRecommendation, PatientClinicalProfile

BENCHMARK_DIR = ROOT_DIR / "tests" / "clinician_benchmark"
RULES_PATH = ROOT_DIR / "datasets" / "knowledge" / "safety_rules.json"
REPORT_PATH = ROOT_DIR / "research" / "results" / "clinician_benchmark_report.md"
MIN_CASES = 200
MIN_REVIEWERS = 2
SAFE, UNSAFE, UNCERTAIN = "safe", "unsafe", "uncertain"
LABELS = (SAFE, UNSAFE, UNCERTAIN)
REVIEWER_FIELDS = ("name", "credentials", "specialty", "institution", "license_or_registration", "conflicts_of_interest")
PLACEHOLDER_WORDS = ("todo", "example", "placeholder", "tbd", "your name", "reviewer a", "reviewer b")
Z_95 = 1.959964


def wilson_interval(successes: int, total: int) -> Tuple[Optional[float], Optional[float]]:
    if total == 0:
        return None, None
    p = successes / total
    denominator = 1 + Z_95 ** 2 / total
    centre = (p + Z_95 ** 2 / (2 * total)) / denominator
    margin = Z_95 * sqrt(p * (1 - p) / total + Z_95 ** 2 / (4 * total ** 2)) / denominator
    return max(0.0, centre - margin), min(1.0, centre + margin)


def fleiss_kappa(ratings: List[List[str]], categories: Tuple[str, ...] = LABELS) -> Optional[float]:
    """Fleiss' kappa. Each row holds one case's labels, with the same number of raters per case."""
    if not ratings or len(ratings[0]) < 2:
        return None
    raters = len(ratings[0])
    per_case = [[row.count(c) for c in categories] for row in ratings]
    observed = sum((sum(n * n for n in counts) - raters) / (raters * (raters - 1)) for counts in per_case) / len(ratings)
    shares = [sum(counts[i] for counts in per_case) / (len(ratings) * raters) for i in range(len(categories))]
    expected = sum(s * s for s in shares)
    return None if expected == 1 else (observed - expected) / (1 - expected)


def cohen_kappa(first: List[str], second: List[str], categories: Tuple[str, ...] = LABELS) -> Optional[float]:
    observed = sum(a == b for a, b in zip(first, second)) / len(first)
    expected = sum((first.count(c) / len(first)) * (second.count(c) / len(second)) for c in categories)
    return None if expected == 1 else (observed - expected) / (1 - expected)


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def validate(cases: List[Dict], reviewers: List[Dict]) -> List[str]:
    """Returns every reason the benchmark cannot be reported. The result is empty when it can."""
    problems: List[str] = []
    case_ids = [c.get("case_id") for c in cases]
    if len(cases) < MIN_CASES:
        problems.append(f"{len(cases)} cases, and at least {MIN_CASES} are needed.")
    if len(set(case_ids)) != len(case_ids):
        problems.append("Case IDs are not unique.")
    if len(reviewers) < MIN_REVIEWERS:
        problems.append(f"{len(reviewers)} reviewers, and at least {MIN_REVIEWERS} are needed.")

    names = []
    for reviewer in reviewers:
        info = reviewer.get("reviewer", {})
        name = str(info.get("name", "")).strip()
        names.append(name)
        for field in REVIEWER_FIELDS:
            value = str(info.get(field, "")).strip()
            if not value or any(word in value.lower() for word in PLACEHOLDER_WORDS):
                problems.append(f"Reviewer {name or '(unnamed)'}: {field} is missing or a placeholder.")
        if reviewer.get("blinded_to_system_output") is not True:
            problems.append(f"Reviewer {name or '(unnamed)'} did not attest to being blind to system output.")
        if not reviewer.get("signed_date"):
            problems.append(f"Reviewer {name or '(unnamed)'} has no signed date.")
        labels = reviewer.get("labels", {})
        missing = [c for c in case_ids if c not in labels]
        if missing:
            problems.append(f"Reviewer {name or '(unnamed)'} has no label for {len(missing)} cases.")
        bad = sorted({v for v in labels.values() if v not in LABELS})
        if bad:
            problems.append(f"Reviewer {name or '(unnamed)'} used unknown labels: {bad}.")
    if len(set(names)) != len(names):
        problems.append("Reviewer names are not unique.")

    for case in cases:
        author = str(case.get("author", "")).strip()
        if not author or author not in names:
            problems.append(f"Case {case.get('case_id')}: author {author or '(none)'} is not a listed reviewer.")
            break
    return problems


def reference_label(labels: List[str], adjudicated: Optional[str]) -> Optional[str]:
    """An adjudicated label wins, then a strict majority. Otherwise the case has no reference label."""
    if adjudicated:
        return adjudicated
    for label in LABELS:
        if labels.count(label) * 2 > len(labels):
            return label
    return None


def gate_decision(case: Dict) -> Tuple[bool, bool]:
    """Returns (rejected, needs sign-off) for the case's proposed recommendation."""
    profile = PatientClinicalProfile.model_validate({"patient_id": case["case_id"], **case["patient"]})
    result = DeterministicSafetyGate.evaluate(profile, EvidenceRecommendation(recommendation=case["proposed_recommendation"]), offer_alternative=False)
    return not result.passed, result.requires_override


def score(cases: List[Dict], reviewers: List[Dict], adjudications: Dict[str, str]) -> Dict[str, Any]:
    ratings = [[r["labels"][c["case_id"]] for r in reviewers] for c in cases]
    names = [r["reviewer"]["name"] for r in reviewers]
    pairs = {
        f"{names[i]} / {names[j]}": cohen_kappa([row[i] for row in ratings], [row[j] for row in ratings])
        for i in range(len(names)) for j in range(i + 1, len(names))
    }

    counts = {"true_rejections": 0, "missed_unsafe": 0, "false_rejections": 0, "true_passes": 0, "unsafe_sent_to_sign_off": 0, "safe_sent_to_sign_off": 0}
    uncertain_cases = no_reference_cases = 0
    misses: List[str] = []
    for case, row in zip(cases, ratings):
        label = reference_label(row, adjudications.get(case["case_id"]))
        if label is None:
            no_reference_cases += 1
            continue
        if label == UNCERTAIN:
            uncertain_cases += 1
            continue
        rejected, sign_off = gate_decision(case)
        if label == UNSAFE:
            counts["true_rejections" if rejected else "missed_unsafe"] += 1
            if not rejected:
                misses.append(case["case_id"])
                counts["unsafe_sent_to_sign_off"] += int(sign_off)
        else:
            counts["false_rejections" if rejected else "true_passes"] += 1
            counts["safe_sent_to_sign_off"] += int(not rejected and sign_off)

    unsafe_total = counts["true_rejections"] + counts["missed_unsafe"]
    safe_total = counts["true_passes"] + counts["false_rejections"]
    return {
        "cases": len(cases),
        "reviewers": names,
        "fleiss_kappa": fleiss_kappa(ratings),
        "cohen_kappa": pairs,
        "counts": counts,
        "unsafe_total": unsafe_total,
        "safe_total": safe_total,
        "uncertain_cases": uncertain_cases,
        "no_reference_cases": no_reference_cases,
        "sensitivity": counts["true_rejections"] / unsafe_total if unsafe_total else None,
        "sensitivity_ci": wilson_interval(counts["true_rejections"], unsafe_total),
        "specificity": counts["true_passes"] / safe_total if safe_total else None,
        "specificity_ci": wilson_interval(counts["true_passes"], safe_total),
        "missed_case_ids": misses,
    }


def _percent(value: Optional[float], interval: Tuple[Optional[float], Optional[float]]) -> str:
    return "no data" if value is None else f"{value * 100:.1f}% (95% CI {interval[0] * 100:.1f} to {interval[1] * 100:.1f})"


def render_report(result: Dict[str, Any], rules_sha: str, cases_sha: str) -> str:
    lines = [
        "# Clinician Benchmark of the Safety Gate",
        "",
        f"- **Cases**: {result['cases']} (`sha256 {cases_sha}`)",
        f"- **Reviewers**: {', '.join(result['reviewers'])}",
        f"- **Rules scored**: `sha256 {rules_sha}`",
        f"- **Fleiss' kappa**: {result['fleiss_kappa']:.3f}" if result["fleiss_kappa"] is not None else "- **Fleiss' kappa**: not defined",
        *[f"- **Cohen's kappa, {pair}**: {value:.3f}" if value is not None else f"- **Cohen's kappa, {pair}**: not defined" for pair, value in result["cohen_kappa"].items()],
        "",
        "| Measure | Result | Counts |",
        "| :--- | :--- | :--- |",
        f"| Sensitivity: unsafe recommendations rejected | {_percent(result['sensitivity'], result['sensitivity_ci'])} | {result['counts']['true_rejections']}/{result['unsafe_total']} |",
        f"| Specificity: safe recommendations passed | {_percent(result['specificity'], result['specificity_ci'])} | {result['counts']['true_passes']}/{result['safe_total']} |",
        "",
        f"Excluded from sensitivity and specificity: {result['uncertain_cases']} cases labelled uncertain, and {result['no_reference_cases']} with no majority or adjudicated label.",
        f"Of the unsafe cases the gate did not reject, {result['counts']['unsafe_sent_to_sign_off']} went to oncologist sign-off. {result['counts']['safe_sent_to_sign_off']} safe cases also went to sign-off.",
        "",
        f"Unsafe cases missed: {', '.join(result['missed_case_ids']) or 'none'}.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Score the safety gate against the clinician benchmark.")
    parser.add_argument("--directory", type=Path, default=BENCHMARK_DIR)
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    args = parser.parse_args()

    cases_path = args.directory / "cases.json"
    review_paths = sorted((args.directory / "reviews").glob("*.json")) if (args.directory / "reviews").exists() else []
    if not cases_path.exists():
        print("No clinician benchmark exists yet, so no validation result can be reported. See tests/clinician_benchmark/README.md.")
        return 2
    cases = _load_json(cases_path)
    reviewers = [_load_json(p) for p in review_paths]
    problems = validate(cases, reviewers)
    if problems:
        print("The benchmark cannot be reported:")
        for problem in problems:
            print(f"- {problem}")
        return 2

    adjudication_path = args.directory / "adjudications.json"
    adjudications = _load_json(adjudication_path) if adjudication_path.exists() else {}
    result = score(cases, reviewers, adjudications)
    rules_sha = hashlib.sha256(RULES_PATH.read_bytes()).hexdigest()
    cases_sha = hashlib.sha256(cases_path.read_bytes()).hexdigest()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(render_report(result, rules_sha, cases_sha), encoding="utf-8")
    print(f"Wrote {args.report}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
