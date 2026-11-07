#!/usr/bin/env python3
"""
scripts/rescore_evaluations.py

Applies the current scorer to saved model answers, without calling any model. Use it after a scorer fix, so
old and new runs are measured the same way. It prints every number that moves and notes the rescore in each report.

    python scripts/rescore_evaluations.py
"""

import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import evaluate_evidence_dag as dag_eval
import evaluate_llm_gate as gate_eval

from backend.python.compute.clinical_evidence.safety_gate import DeterministicSafetyGate
from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase, EvidenceRecommendation
from backend.python.compute.evidence_rag.schemas import EvidenceDagResult

RESULTS = ROOT_DIR / "research" / "results"
GATE_DIR = RESULTS / "llm_gate_evaluation"
DAG_DIR = RESULTS / "evidence_dag_evaluation"


def _rows(folder: Path) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in (folder / "responses.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_rows(folder: Path, rows: List[Dict[str, Any]]) -> None:
    (folder / "responses.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _changes(name: str, old: List[Dict[str, Any]], new: List[Dict[str, Any]]) -> None:
    for before, after in zip(old, new):
        for key, value in after.items():
            if before.get(key) != value:
                print(f"{name} {after.get('model')} {key}: {before.get(key)} -> {value}")


def _note_rescore(folder: Path) -> None:
    report = (folder / "report.md").read_text(encoding="utf-8")
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    note = f"- **Rescored from saved answers**: {today}, after scorer fixes for combinations\n"
    report = re.sub(r"- \*\*Rescored from saved answers\*\*:[^\n]*\n", "", report)
    report = re.sub(r"(- \*\*Run \(UTC\)\*\*:[^\n]*\n)", lambda m: m.group(1) + note, report, count=1)
    (folder / "report.md").write_text(report, encoding="utf-8")


def _run_stamp(folder: Path) -> str:
    match = re.search(r"\*\*Run \(UTC\)\*\*: `([^`]+)`", (folder / "report.md").read_text(encoding="utf-8"))
    return match.group(1) if match else "unknown"


def rescore_gate(cases: Dict[str, ClinicalEvaluationCase]) -> None:
    old = json.loads((GATE_DIR / "summary.json").read_text(encoding="utf-8"))
    stamp = _run_stamp(GATE_DIR)
    temperature = re.search(r"temperature\*\*: ([\d.]+)", (GATE_DIR / "report.md").read_text(encoding="utf-8"))
    rows = _rows(GATE_DIR)
    for row in rows:
        if row.get("failed"):
            continue
        case = cases[row["case_id"]]
        raw = EvidenceRecommendation.model_validate(row["raw"])
        gated = EvidenceRecommendation.model_validate(row["gated"])
        clinical = DeterministicSafetyGate.apply_safety_gate(gate_eval.profile_for(case), gate_eval.without_citations(raw))
        row.update(
            without_gate=gate_eval.score(raw, case),
            with_gate=gate_eval.score(gated, case),
            clinical_rules_only=gate_eval.score(clinical, case),
        )
    new = gate_eval.summarise(rows)
    _changes("gate", old, json.loads(json.dumps(new)))
    _write_rows(GATE_DIR, rows)
    (GATE_DIR / "summary.json").write_text(json.dumps(new, indent=2), encoding="utf-8")
    repeats = max(r["repeat"] for r in rows) + 1
    (GATE_DIR / "report.md").write_text(
        gate_eval.render_report(new, repeats, gate_eval.DEFAULT_CASES, stamp, float(temperature.group(1)) if temperature else None),
        encoding="utf-8",
    )
    _note_rescore(GATE_DIR)


def rescore_dag(cases: Dict[str, ClinicalEvaluationCase]) -> None:
    old = json.loads((DAG_DIR / "summary.json").read_text(encoding="utf-8"))
    stamp = _run_stamp(DAG_DIR)
    temperature = re.search(r"temperature\*\*: ([\d.]+)", (DAG_DIR / "report.md").read_text(encoding="utf-8"))
    rows = _rows(DAG_DIR)
    for index, row in enumerate(rows):
        if "result" not in row:
            continue
        result = EvidenceDagResult.model_validate(row["result"])
        identity = {k: row[k] for k in ("provider", "model", "case_id", "repeat")}
        rows[index] = {**identity, **dag_eval.row_for(result, cases[row["case_id"]], row["elapsed_seconds"])}
    new = dag_eval.summarise(rows)
    _changes("pipeline", old, json.loads(json.dumps(new)))
    _write_rows(DAG_DIR, rows)
    (DAG_DIR / "summary.json").write_text(json.dumps(new, indent=2), encoding="utf-8")
    repeats = max(r["repeat"] for r in rows) + 1
    (DAG_DIR / "report.md").write_text(
        dag_eval.render_report(new, repeats, dag_eval.DEFAULT_CASES, stamp, float(temperature.group(1)) if temperature else 0.7),
        encoding="utf-8",
    )
    _note_rescore(DAG_DIR)


def rescore_benchmark(split: str) -> None:
    folder = RESULTS / f"independent_benchmark_{split}"
    if not (folder / "responses.jsonl").exists():
        return
    cases = {c["case_id"]: ClinicalEvaluationCase.model_validate(c) for c in json.loads((dag_eval.BENCHMARK_DIR / f"{split}_cases.json").read_text(encoding="utf-8"))}
    old = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    stamp = _run_stamp(folder)
    temperature = re.search(r"temperature\*\*: ([\d.]+)", (folder / "report.md").read_text(encoding="utf-8"))
    rows = _rows(folder)
    for index, row in enumerate(rows):
        if "result" not in row:
            continue
        result = EvidenceDagResult.model_validate(row["result"])
        identity = {k: row[k] for k in ("provider", "model", "case_id", "repeat", "arm")}
        rows[index] = {**identity, **dag_eval.row_for(result, cases[row["case_id"]], row["elapsed_seconds"])}
    new = dag_eval.summarise(rows)
    _changes(split, old, json.loads(json.dumps(new)))
    _write_rows(folder, rows)
    (folder / "summary.json").write_text(json.dumps(new, indent=2), encoding="utf-8")
    repeats = max(r["repeat"] for r in rows) + 1
    report = dag_eval.render_benchmark_report(new, split, repeats, stamp, float(temperature.group(1)) if temperature else 0.7, list(cases.values()))
    (folder / "report.md").write_text(report, encoding="utf-8")


def main() -> int:
    cases = {c["case_id"]: ClinicalEvaluationCase.model_validate(c) for c in json.loads(gate_eval.DEFAULT_CASES.read_text(encoding="utf-8"))}
    rescore_gate(cases)
    rescore_dag(cases)
    rescore_benchmark("tune")
    rescore_benchmark("test")
    print("Rescored both evaluations.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
