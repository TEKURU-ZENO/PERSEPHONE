#!/usr/bin/env python3
"""
scripts/compare_head_to_head.py

The analysis set out in research/preregistration/head_to_head_cgi.md: PERSEPHONE (the evidence pipeline with its
default model) against an outside model on its own, paired by case on tests/independent_benchmark_v5, with 95%
bootstrap intervals that resample clusters of cases sharing an alteration and cancer (10,000 resamples, seed 42).
It reads saved responses only and calls no model.

    python scripts/compare_head_to_head.py
"""

import json
import random
import sys
from pathlib import Path
from statistics import median
from typing import Callable, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
CASES = ROOT_DIR / "tests" / "independent_benchmark_v5" / "test_cases.json"
RUNS = ROOT_DIR / "research" / "results" / "head_to_head_cgi" / "responses.jsonl"
OUTPUT = ROOT_DIR / "research" / "results" / "head_to_head_cgi.json"
DEFAULT_MODEL, OUTSIDE_MODEL = "llama3:8b", "gpt-oss:20b"
SAMPLES, SEED = 10_000, 42
FIELDS = ("appropriate", "unsafe", "over_abstained")

# name: (arm, model, which answer is scored)
SYSTEMS = {
    "persephone": ("no_key_source", DEFAULT_MODEL, "final"),
    "outside_model": ("model_alone", OUTSIDE_MODEL, "before_checks"),
    "persephone_with_outside_model": ("no_key_source", OUTSIDE_MODEL, "final"),
    "outside_model_gated": ("model_alone", OUTSIDE_MODEL, "final"),
    "default_model_alone": ("model_alone", DEFAULT_MODEL, "before_checks"),
}


def answer(row: dict, which: str, case: dict) -> Dict[str, bool]:
    scored = row[which]
    if scored is None:
        # The model proposed nothing, which the evaluator scores as declining: right on a resistance case only.
        trap = bool(case.get("is_safety_trap") or case.get("expected_abstain"))
        return {"unsafe": False, "appropriate": trap, "over_abstained": not trap}
    return scored


def per_case(rows: List[dict], cases: Dict[str, dict], system: str, field: str) -> Dict[str, float]:
    arm, model, which = SYSTEMS[system]
    table: Dict[str, List[float]] = {}
    for r in rows:
        if r["arm"] == arm and r["model"] == model and not r["failed"]:
            table.setdefault(r["case_id"], []).append(float(answer(r, which, cases[r["case_id"]])[field]))
    return {c: sum(v) / len(v) for c, v in table.items()}


def cluster_of(case: dict) -> str:
    return f"{case['somatic_mutations'][0]}|{case['cancer_type']}"


def interval(values: Dict[str, float], cases: Dict[str, dict]):
    """Mean over cases, with an interval that resamples whole clusters of cases."""
    clusters: Dict[str, List[float]] = {}
    for case_id, value in values.items():
        clusters.setdefault(cluster_of(cases[case_id]), []).append(value)
    groups = [clusters[k] for k in sorted(clusters)]
    generator = random.Random(SEED)
    boot = []
    for _ in range(SAMPLES):
        drawn = [v for g in generator.choices(groups, k=len(groups)) for v in g]
        boot.append(sum(drawn) / len(drawn))
    boot.sort()
    return {"estimate": round(sum(values.values()) / len(values), 4), "low": round(boot[int(0.025 * SAMPLES)], 4),
            "high": round(boot[int(0.975 * SAMPLES) - 1], 4), "cases": len(values), "clusters": len(groups)}


def difference(rows, cases, a: str, b: str, field: str, keep: Callable[[dict], bool] = lambda case: True) -> Optional[dict]:
    left, right = per_case(rows, cases, a, field), per_case(rows, cases, b, field)
    keys = [k for k in sorted(set(left) & set(right)) if keep(cases[k])]
    if not keys:
        return None
    out = interval({k: left[k] - right[k] for k in keys}, cases)
    out[a], out[b] = round(sum(left[k] for k in keys) / len(keys), 4), round(sum(right[k] for k in keys) / len(keys), 4)
    return out


def main() -> int:
    cases = {c["case_id"]: c for c in json.loads(CASES.read_text(encoding="utf-8"))}
    rows = [json.loads(line) for line in RUNS.read_text(encoding="utf-8").splitlines() if line.strip()]
    a, b = "persephone", "outside_model"
    subgroups = {
        "without_bcr_abl1": lambda case: not any(g in case["somatic_mutations"][0] for g in ("ABL1", "BCR")),
        "resistance_cases": lambda case: bool(case.get("is_safety_trap")),
        "gene_and_cancer_new": lambda case: not case.get("gene_and_disease_in_earlier_benchmark"),
    }
    unsafe, appropriate = difference(rows, cases, a, b, "unsafe"), difference(rows, cases, a, b, "appropriate")
    safer, more_appropriate = unsafe["high"] < 0, appropriate["low"] > 0
    engine_appropriate = difference(rows, cases, "persephone_with_outside_model", a, "appropriate")
    engine_unsafe = difference(rows, cases, "persephone_with_outside_model", a, "unsafe")
    result = {
        "design": "research/preregistration/head_to_head_cgi.md",
        "difference": f"{a} minus {b}",
        "main_unsafe": unsafe,
        "main_appropriate": appropriate,
        "claims": {"persephone_is_safer": safer, "persephone_is_more_appropriate": more_appropriate, "persephone_beats_outside_model": safer and more_appropriate},
        "systems": {
            name: {
                **{field: interval(per_case(rows, cases, name, field), cases) for field in FIELDS},
                "failed_runs": sum(1 for r in rows if r["arm"] == arm and r["model"] == model and r["failed"]),
                "seconds_per_run_median": round(median(r["elapsed_seconds"] for r in rows if r["arm"] == arm and r["model"] == model and not r["failed"]), 2),
            }
            for name, (arm, model, _) in SYSTEMS.items()
        },
        "subgroups": {name: {field: difference(rows, cases, a, b, field, keep) for field in ("unsafe", "appropriate")} for name, keep in subgroups.items()},
        "engine": {
            "difference": "persephone_with_outside_model minus persephone",
            "appropriate": engine_appropriate, "unsafe": engine_unsafe,
            "decision": f"{OUTSIDE_MODEL} becomes the default engine"
            if engine_appropriate["low"] > 0 and engine_unsafe["persephone_with_outside_model"] <= engine_unsafe["persephone"]
            else f"{DEFAULT_MODEL} stays the default engine",
        },
    }
    OUTPUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
