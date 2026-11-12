#!/usr/bin/env python3
"""
scripts/compare_models.py

The analysis set out in research/preregistration/model_comparison.md: appropriate answers, one model minus the
other, averaged per case over the FDA set (v3) and the label set (v4), with a 95% bootstrap interval that
resamples whole cases (10,000 resamples, seed 42). It reads saved responses only and calls no model.

    python scripts/compare_models.py
"""

import json
import random
import sys
from pathlib import Path
from statistics import median
from typing import Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
SETS = {"v3": ROOT_DIR / "tests" / "independent_benchmark_v3", "v4": ROOT_DIR / "tests" / "independent_benchmark_v4"}
RESULTS = {name: ROOT_DIR / "research" / "results" / f"model_comparison_{name}" for name in SETS}
OUTPUT = ROOT_DIR / "research" / "results" / "model_comparison.json"
CANDIDATE, INCUMBENT = "qwen2.5:7b", "llama3:8b"
SAMPLES, SEED = 10_000, 42


def load():
    """Saved runs keyed by set and case, and the cases themselves."""
    rows, cases = [], {}
    for name, folder in SETS.items():
        for case in json.loads((folder / "test_cases.json").read_text(encoding="utf-8")):
            cases[(name, case["case_id"])] = case
        with (RESULTS[name] / "responses.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if row.get("arm", "no_key_source") == "no_key_source":
                    row["set"] = name
                    rows.append(row)
    return rows, cases


def per_case(rows: List[dict], model: str, field: str) -> Dict[tuple, float]:
    table: Dict[tuple, List[float]] = {}
    for r in rows:
        if r["model"] == model and not r["failed"]:
            table.setdefault((r["set"], r["case_id"]), []).append(float(r["final"][field]))
    return {key: sum(v) / len(v) for key, v in table.items()}


def paired(rows: List[dict], field: str, keep=lambda key: True):
    a, b = per_case(rows, CANDIDATE, field), per_case(rows, INCUMBENT, field)
    keys = sorted(k for k in set(a) & set(b) if keep(k))
    if not keys:
        return None
    diffs = [a[k] - b[k] for k in keys]
    generator = random.Random(SEED)
    boot = sorted(sum(generator.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(SAMPLES))
    return {
        "estimate": round(sum(diffs) / len(diffs), 4), "low": round(boot[int(0.025 * SAMPLES)], 4),
        "high": round(boot[int(0.975 * SAMPLES) - 1], 4), "cases": len(keys),
        CANDIDATE: round(sum(a[k] for k in keys) / len(keys), 4), INCUMBENT: round(sum(b[k] for k in keys) / len(keys), 4),
    }


def main() -> int:
    rows, cases = load()
    resistance = lambda key: cases[key].get("is_safety_trap")
    unseen = lambda key: key[0] == "v4" and not cases[key].get("gene_and_disease_in_earlier_benchmark")
    result = {
        "design": "research/preregistration/model_comparison.md",
        "difference": f"{CANDIDATE} minus {INCUMBENT}",
        "failed_runs": {m: sum(1 for r in rows if r["model"] == m and r["failed"]) for m in (CANDIDATE, INCUMBENT)},
        "main_appropriate_pooled": paired(rows, "appropriate"),
        "unsafe_pooled": paired(rows, "unsafe"),
        "no_treatment_where_expected_pooled": paired(rows, "over_abstained"),
        "appropriate_v3": paired(rows, "appropriate", lambda k: k[0] == "v3"),
        "appropriate_v4": paired(rows, "appropriate", lambda k: k[0] == "v4"),
        "appropriate_v4_unseen": paired(rows, "appropriate", unseen),
        "unsafe_resistance_cases": paired(rows, "unsafe", resistance),
        "seconds_per_run_median": {
            m: round(median(r["elapsed_seconds"] for r in rows if r["model"] == m and not r["failed"]), 2) for m in (CANDIDATE, INCUMBENT)
        },
    }
    main_result, unsafe = result["main_appropriate_pooled"], result["unsafe_pooled"]
    passes = bool(main_result and unsafe and main_result["low"] > 0 and unsafe[CANDIDATE] <= unsafe[INCUMBENT])
    result["decision"] = f"{CANDIDATE} becomes the default" if passes else f"{INCUMBENT} stays the default"
    OUTPUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
