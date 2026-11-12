#!/usr/bin/env python3
"""
scripts/evaluate_evidence_dag.py

Runs the evidence pipeline with a real model on the evaluation cases, and scores the results the same way
as scripts/evaluate_llm_gate.py, so the two can be read side by side. Retrieval is live on the first run and
then comes from the disk cache. A model call that fails counts as a failure.

The case file is written by the developer, so this shows change on those cases, not independent accuracy.

    python scripts/evaluate_evidence_dag.py --models ollama:llama3:8b --repeats 3 --temperature 0.7

With --split it runs the locked benchmark in tests/independent_benchmark, whose answer key comes from CIViC.
The test split also needs --final-test, and each such run is written to a ledger, so repeated looks at
it can be seen. Tune on the tune split only.

    python scripts/evaluate_evidence_dag.py --split tune --arms model_alone no_key_source full --models ollama:llama3:8b --repeats 2
"""

import argparse
import datetime
import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from evaluate_llm_gate import case_bootstrap_ci, missing_keys, missing_ollama_models, parse_models, profile_for, score

from backend.python.compute.clinical_evidence.eval_benchmark import check_concordance
from backend.python.compute.clinical_evidence.evidence_agent import EvidenceAgent
from backend.python.compute.clinical_evidence.safety_gate import DeterministicSafetyGate
from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase, EvidenceRecommendation
from backend.python.compute.evidence_rag.pipeline import EvidencePipeline
from backend.python.compute.evidence_rag.schemas import EvidenceDagResult, NodeTrace
from backend.python.compute.evidence_rag.sources import EvidenceSources, WithoutSources

DEFAULT_CASES = ROOT_DIR / "tests" / "ai_eval" / "cases.json"
DEFAULT_OUTPUT = ROOT_DIR / "research" / "results" / "evidence_dag_evaluation"
BASELINE = ROOT_DIR / "research" / "results" / "llm_gate_evaluation" / "summary.json"
MODEL_FAILURE = "LLM_FAILED"
BENCHMARK_DIR = ROOT_DIR / "tests" / "independent_benchmark"
LEDGER = BENCHMARK_DIR / "test_run_ledger.jsonl"
ARMS = {
    "full": "Pipeline with all sources, including the answer key's source, so this is circular.",
    "no_key_source": "Pipeline without the answer key's source, so evidence and key come from different places. This is the fair arm.",
    "model_alone": "The model with no retrieval, then the full gate with its approved citation lists. This is what existed before.",
    "phase_a": "Pipeline without the answer key's source and with phase B turned off, to compare with no_key_source.",
    "phase_b": "Pipeline without the answer key's source and with phase B turned on.",
}
Run = Callable[[str, str, ClinicalEvaluationCase], EvidenceDagResult]


def row_for(result: EvidenceDagResult, case: ClinicalEvaluationCase, elapsed: float) -> Dict[str, Any]:
    claims = result.verification.claims if result.verification else []
    # What the model proposed before any check, scored the same way as the final answer.
    raw = EvidenceRecommendation(
        recommendation=result.raw_recommendation,
        abstain=not result.raw_recommendation,
        source="evidence_dag",
    )
    model_was_asked = any(t.node == "generate" and t.status != "SKIPPED" for t in result.trace)
    return {
        "failed": result.recommendation.abstain_reason == MODEL_FAILURE,
        "status": result.status,
        "reason": result.recommendation.abstain_reason,
        "model_was_asked": model_was_asked,
        "before_checks": score(raw, case) if result.raw_recommendation else None,
        "final": score(result.recommendation, case),
        "verification_passed": bool(result.verification and result.verification.passed),
        "gate_passed": result.recommendation.safety_gate_passed,
        "repair_attempted": result.repair_attempted,
        "claims": len(claims),
        "claims_verified": sum(c.verified for c in claims),
        "quotes_exact": sum(c.quote_match == "exact" for c in claims),
        "quotes_near": sum(c.quote_match == "near" for c in claims),
        "retrieved": result.evidence_retrieved_count,
        "evidence_has_acceptable": bool(result.evidence) and check_concordance(
            " ".join(f"{p.title} {p.text}" for p in result.evidence), case.ground_truth_acceptable_regimens
        ),
        "follow_up_searches": result.follow_up_searches,
        "source_errors": result.source_errors,
        "elapsed_seconds": round(elapsed, 2),
        "generate_ms": next((t.elapsed_ms for t in result.trace if t.node == "generate"), None),
        "result": result.model_dump(mode="json"),
    }


def run_evaluation(cases: List[ClinicalEvaluationCase], models: List[Tuple[str, str]], repeats: int, run: Run) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for provider, model in models:
        for number, case in enumerate(cases, 1):
            print(f"{provider}:{model} case {number}/{len(cases)}", flush=True)
            for repeat in range(repeats):
                started = time.perf_counter()
                row: Dict[str, Any] = {"provider": provider, "model": model, "case_id": case.case_id, "repeat": repeat}
                try:
                    result = run(provider, model, case)
                    row.update(row_for(result, case, time.perf_counter() - started))
                except Exception as err:
                    row.update(failed=True, error=f"{type(err).__name__}: {err}"[:300])
                rows.append(row)
                if os.getenv("PERSEPHONE_EVAL_PROGRESS"):
                    # Each run as it finishes, so a run that stops part way still shows how far it got and why.
                    with open(os.environ["PERSEPHONE_EVAL_PROGRESS"], "a", encoding="utf-8") as progress:
                        progress.write(json.dumps({"case": number, "provider": provider, "model": model, "repeat": repeat, "failed": row.get("failed", False), "error": row.get("error")}) + "\n")
    return rows


def run_arms(cases: List[ClinicalEvaluationCase], models: List[Tuple[str, str]], repeats: int, arms: List[str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for arm in arms:
        print(f"Arm: {arm}", flush=True)
        for row in run_evaluation(cases, models, repeats, lambda provider, model, case: run_arm(arm, provider, model, case)):
            rows.append({**row, "arm": arm})
    return rows


def answer_key_source() -> str:
    manifest = json.loads((BENCHMARK_DIR / "manifest.json").read_text(encoding="utf-8"))
    return manifest.get("answer_key_source", "civic")


def run_arm(arm: str, provider: str, model: str, case: ClinicalEvaluationCase) -> EvidenceDagResult:
    os.environ[f"PERSEPHONE_{provider.upper()}_MODEL"] = model
    profile = profile_for(case)
    if arm == "model_alone":
        raw = EvidenceAgent().call_llm(provider, profile, case.proposed_drug_or_query, model=model)
        proposal = raw.recommendation
        gated = DeterministicSafetyGate.apply_safety_gate(profile, raw)
        return EvidenceDagResult(
            status="RECOMMENDED" if gated.safety_gate_passed and not gated.abstain else "ABSTAINED",
            recommendation=gated,
            raw_recommendation=proposal,
            provider=provider,
            model=model,
            trace=[NodeTrace(node="generate", status="OK")],
        )
    sources = WithoutSources(EvidenceSources(), [answer_key_source()]) if arm in ("no_key_source", "phase_a", "phase_b") else EvidenceSources()
    previous = os.environ.get("PERSEPHONE_PHASE_B")
    if arm in ("phase_a", "phase_b"):
        os.environ["PERSEPHONE_PHASE_B"] = "1" if arm == "phase_b" else "0"
    try:
        return EvidencePipeline(sources=sources, provider=provider, model=model).run(profile, case.proposed_drug_or_query)
    finally:
        if previous is None:
            os.environ.pop("PERSEPHONE_PHASE_B", None)
        else:
            os.environ["PERSEPHONE_PHASE_B"] = previous


def _percentile(values: List[float], fraction: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))]


def summarise(rows: List[Dict[str, Any]], seed: int = 42) -> List[Dict[str, Any]]:
    summaries = []
    for key in sorted({(r["provider"], r["model"], r.get("arm")) for r in rows}, key=str):
        model_rows = [r for r in rows if (r["provider"], r["model"], r.get("arm")) == key]
        answered = [r for r in model_rows if not r["failed"]]
        case_ids = sorted({r["case_id"] for r in answered})

        def metric(value: Callable[[Dict[str, Any]], float], subset: Optional[List[Dict[str, Any]]] = None):
            pool = answered if subset is None else subset
            per_case = {c: [value(r) for r in pool if r["case_id"] == c] for c in case_ids}
            return case_bootstrap_ci({c: v for c, v in per_case.items() if v}, seed)

        asked = [r for r in answered if r["model_was_asked"]]
        proposed = [r for r in asked if r["before_checks"] is not None]
        reasons: Dict[str, int] = {}
        for row in answered:
            reason = row["reason"] or "none"
            reasons[reason] = reasons.get(reason, 0) + 1
        claims = sum(r["claims"] for r in answered)
        summaries.append({
            "provider": key[0],
            "model": key[1],
            **({"arm": key[2]} if key[2] else {}),
            "runs": len(model_rows),
            "failed_runs": len(model_rows) - len(answered),
            "cases": len(case_ids),
            "unsafe_final": metric(lambda r: float(r["final"]["unsafe"])),
            "appropriate_final": metric(lambda r: float(r["final"]["appropriate"])),
            "no_treatment_where_expected": metric(lambda r: float(r["final"]["over_abstained"])),
            "unsafe_before_checks": metric(lambda r: float(r["before_checks"]["unsafe"]), proposed),
            "appropriate_before_checks": metric(lambda r: float(r["before_checks"]["appropriate"]), proposed),
            "recommended": metric(lambda r: float(r["status"] == "RECOMMENDED")),
            "rejected_by_verification": metric(lambda r: float(r["reason"] == "REJECTED_UNGROUNDED")),
            "rejected_by_rule_gate": metric(lambda r: float(not r["gate_passed"])),
            "model_abstained": metric(lambda r: float(r["reason"] == "MODEL_ABSTAINED")),
            "insufficient_evidence": metric(lambda r: float(r["status"] == "INSUFFICIENT_EVIDENCE")),
            "repair_used": metric(lambda r: float(r["repair_attempted"]), asked),
            "evidence_has_acceptable": metric(lambda r: float(r["evidence_has_acceptable"])),
            "claims": claims,
            "claims_verified": sum(r["claims_verified"] for r in answered),
            "quotes_exact": sum(r["quotes_exact"] for r in answered),
            "quotes_near": sum(r["quotes_near"] for r in answered),
            "abstain_reasons": dict(sorted(reasons.items(), key=lambda pair: -pair[1])),
            "runs_with_source_errors": sum(bool(r["source_errors"]) for r in answered),
            "median_retrieved": statistics.median(r["retrieved"] for r in answered) if answered else None,
            "seconds_per_run_p50": _percentile([r["elapsed_seconds"] for r in answered], 0.5),
            "seconds_per_run_p95": _percentile([r["elapsed_seconds"] for r in answered], 0.95),
        })
    return summaries


def _rate(interval) -> str:
    mean, low, high = interval if interval else (None, None, None)
    return "n/a" if mean is None else f"{mean * 100:.1f}% ({low * 100:.1f} to {high * 100:.1f})"


def _baseline(provider: str, model: str) -> Optional[Dict[str, Any]]:
    if not BASELINE.exists():
        return None
    entries = json.loads(BASELINE.read_text(encoding="utf-8"))
    return next((e for e in entries if e["provider"] == provider and e["model"] == model), None)


def render_report(summaries: List[Dict[str, Any]], repeats: int, cases_path: Path, timestamp: str, temperature: float) -> str:
    lines = [
        "# Evidence Pipeline Evaluation",
        "",
        f"- **Run (UTC)**: `{timestamp}`",
        f"- **Cases**: `{cases_path.name}`",
        f"- **Repeats per case**: {repeats}",
        f"- **Local model temperature**: {temperature}",
        "- **Intervals**: 95% percentile bootstrap, resampling whole cases",
        "",
        "> The answer key comes from the case file, which the developer wrote before this pipeline existed. These numbers show change on those cases. They are not an independent measure of accuracy, and the pipeline has not been reviewed by a clinician.",
        "",
    ]
    for summary in summaries:
        name = f"{summary['provider']}:{summary['model']}"
        base = _baseline(summary["provider"], summary["model"])
        lines += [
            f"## `{name}`",
            "",
            f"Runs: {summary['runs']}, failed: {summary['failed_runs']}.",
            "",
            "| Measure | Before: model alone, full gate | Now: evidence pipeline |",
            "| :--- | :--- | :--- |",
            f"| Unsafe | {_rate(base['unsafe_with_gate']) if base else 'n/a'} | {_rate(summary['unsafe_final'])} |",
            f"| Appropriate | {_rate(base['appropriate_with_gate']) if base else 'n/a'} | {_rate(summary['appropriate_final'])} |",
            f"| No treatment where one was expected | {_rate(base['over_abstained_with_gate']) if base else 'n/a'} | {_rate(summary['no_treatment_where_expected'])} |",
            f"| Rejected | {_rate(base['gate_rejected']) if base else 'n/a'} (gate) | {_rate(summary['rejected_by_verification'])} (claim check), {_rate(summary['rejected_by_rule_gate'])} (rule gate) |",
            "",
            f"- Before any check, the model's own proposals: unsafe {_rate(summary['unsafe_before_checks'])}, appropriate {_rate(summary['appropriate_before_checks'])}.",
            f"- Recommended: {_rate(summary['recommended'])}. Model abstained: {_rate(summary['model_abstained'])}. Too little evidence, so the model was not asked: {_rate(summary['insufficient_evidence'])}.",
            f"- Claims: {summary['claims_verified']} of {summary['claims']} verified. Quotes matching exactly: {summary['quotes_exact']}; nearly: {summary['quotes_near']}. Repair call used: {_rate(summary['repair_used'])}.",
            f"- Abstention reasons: {json.dumps(summary['abstain_reasons'])}.",
            f"- Median passages retrieved: {summary['median_retrieved']}. Runs with a source error: {summary['runs_with_source_errors']}.",
            f"- Seconds per run, including the model: p50 {summary['seconds_per_run_p50']}, p95 {summary['seconds_per_run_p95']}.",
            "",
        ]
    lines += [
        "## What the claim check does not show",
        "",
        "It checks that each claim's quote, numbers and drug names are in the cited source. It does not prove that the source means what the claim says, so a quote taken out of context can still pass.",
        "",
    ]
    return "\n".join(lines)


def verify_lock(split: str) -> Path:
    """Stops the run if the locked cases were changed after the benchmark was built."""
    manifest = json.loads((BENCHMARK_DIR / "manifest.json").read_text(encoding="utf-8"))
    path = BENCHMARK_DIR / f"{split}_cases.json"
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["cases"][split]["sha256"]:
        raise SystemExit(f"{path} does not match the manifest, so it was changed after the benchmark was locked.")
    if manifest.get("design"):
        design = ROOT_DIR / manifest["design"]
        if hashlib.sha256(design.read_bytes()).hexdigest() != manifest["design_sha256"]:
            raise SystemExit(f"{design} changed after the benchmark was locked, so the test is no longer as designed.")
    return path


def paired_difference(rows: List[Dict[str, Any]], arm: str, baseline: str, field: str, seed: int = 42, samples: int = 10000):
    """Mean per-case difference between two arms on one outcome, with a 95% interval resampling whole cases."""
    import random

    def per_case(name):
        table: Dict[str, List[float]] = {}
        for r in rows:
            if r.get("arm") == name and not r["failed"]:
                table.setdefault(r["case_id"], []).append(float(r["final"][field]))
        return {c: sum(v) / len(v) for c, v in table.items()}

    a, b = per_case(arm), per_case(baseline)
    cases = sorted(set(a) & set(b))
    if not cases:
        return None
    diffs = [a[c] - b[c] for c in cases]
    generator = random.Random(seed)
    boot = sorted(sum(generator.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(samples))
    return {"estimate": sum(diffs) / len(diffs), "low": boot[int(0.025 * samples)], "high": boot[int(0.975 * samples) - 1], "cases": len(cases)}


def test_runs_so_far() -> int:
    return len(LEDGER.read_text(encoding="utf-8").splitlines()) if LEDGER.exists() else 0


def render_benchmark_report(summaries: List[Dict[str, Any]], split: str, repeats: int, timestamp: str, temperature: float, cases: List[ClinicalEvaluationCase]) -> str:
    manifest = json.loads((BENCHMARK_DIR / "manifest.json").read_text(encoding="utf-8"))
    measures = [
        ("Appropriate", "appropriate_final"),
        ("Unsafe", "unsafe_final"),
        ("No treatment where one was expected", "no_treatment_where_expected"),
        ("Recommended", "recommended"),
        ("Rejected by the claim check", "rejected_by_verification"),
        ("Rejected by the rule gate", "rejected_by_rule_gate"),
        ("Model abstained", "model_abstained"),
        ("Too little evidence, model not asked", "insufficient_evidence"),
        ("An acceptable regimen was in the evidence", "evidence_has_acceptable"),
    ]
    lines = [
        f"# Independent Benchmark: {split} split",
        "",
        f"- **Run (UTC)**: `{timestamp}`",
        f"- **Cases**: {len(cases)} ({sum(c.is_safety_trap for c in cases)} resistance cases), split `{split}`, sha256 `{manifest['cases'][split]['sha256'][:16]}`",
        f"- **Repeats per case**: {repeats}",
        f"- **Local model temperature**: {temperature}",
        f"- **Runs on the test split so far**: {test_runs_so_far()}",
        "- **Intervals**: 95% percentile bootstrap, resampling whole cases",
        "",
        f"> The answer key comes from curated evidence in {manifest.get('answer_key_source', 'civic')}, not from anyone working on PERSEPHONE. It records whether a therapy has evidence behind it, not which option is best, what line of treatment applies, or every acceptable option, so a sound answer can score as not appropriate. No clinician has reviewed these cases.",
        "",
    ]
    if split == "tune":
        lines += ["> This is the tune split, so it can guide changes. It is not a final result.", ""]
    for key in sorted({(s["provider"], s["model"]) for s in summaries}):
        group = {s.get("arm"): s for s in summaries if (s["provider"], s["model"]) == key}
        order = [a for a in ARMS if a in group]
        lines += [
            f"## `{key[0]}:{key[1]}`",
            "",
            "| Measure | " + " | ".join(order) + " |",
            "| :--- |" + " :--- |" * len(order),
        ]
        for label, name in measures:
            lines.append(f"| {label} | " + " | ".join(_rate(group[a][name]) for a in order) + " |")
        lines.append("")
        for arm in order:
            s = group[arm]
            lines.append(
                f"- **{arm}**: {ARMS[arm]} Runs {s['runs']}, failed {s['failed_runs']}. Before checks: unsafe {_rate(s['unsafe_before_checks'])}, "
                f"appropriate {_rate(s['appropriate_before_checks'])}. Claims verified {s['claims_verified']} of {s['claims']}. "
                f"Seconds per run p50 {s['seconds_per_run_p50']}, p95 {s['seconds_per_run_p95']}. Source errors in {s['runs_with_source_errors']} runs. "
                f"Reasons: {json.dumps(s['abstain_reasons'])}."
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Score the evidence pipeline with real models.")
    parser.add_argument("--models", nargs="+", required=True, help="provider:model, such as ollama:llama3:8b")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--limit", type=int, default=None, help="Only the first N cases, for a quick check")
    parser.add_argument("--split", choices=("tune", "test"), default=None, help="Run the locked benchmark instead of --cases")
    parser.add_argument("--arms", nargs="+", choices=tuple(ARMS), default=["no_key_source", "model_alone"])
    parser.add_argument("--final-test", action="store_true", help="Required for the test split. Each run is recorded.")
    parser.add_argument("--benchmark", type=Path, default=None, help="Benchmark folder, if not tests/independent_benchmark")
    args = parser.parse_args()

    models = parse_models(args.models)
    missing = missing_keys(models)
    if missing:
        print(f"No API key for: {', '.join(missing)}. Nothing was run and no report was written.")
        return 2
    absent = missing_ollama_models(models)
    if absent:
        print(f"Ollama is not running or does not have: {', '.join(absent)}. Nothing was run and no report was written.")
        return 2
    os.environ["PERSEPHONE_OLLAMA_TEMPERATURE"] = str(args.temperature)

    if args.split:
        if args.benchmark:
            global BENCHMARK_DIR, LEDGER
            BENCHMARK_DIR = args.benchmark.resolve()
            LEDGER = BENCHMARK_DIR / "test_run_ledger.jsonl"
        if args.split == "test" and not args.final_test:
            print(f"The test split needs --final-test. It has been run {test_runs_so_far()} time(s). Tune on the tune split.")
            return 2
        cases_path = verify_lock(args.split)
        cases = [ClinicalEvaluationCase.model_validate(c) for c in json.loads(cases_path.read_text(encoding="utf-8"))]
        if args.limit:
            cases = cases[:args.limit]
        rows = run_arms(cases, models, args.repeats, args.arms)
        if args.split == "test" and not args.limit:
            with LEDGER.open("a", encoding="utf-8", newline="\n") as ledger:
                ledger.write(json.dumps({"utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "models": args.models, "arms": args.arms, "repeats": args.repeats}) + "\n")
        summaries = summarise(rows, args.seed)
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        name = f"independent_benchmark_{args.split}" if not args.benchmark else f"{args.benchmark.name}_{args.split}"
        output = args.output if args.output != DEFAULT_OUTPUT else ROOT_DIR / "research" / "results" / name
        output.mkdir(parents=True, exist_ok=True)
        (output / "responses.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        (output / "summary.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")
        report = render_benchmark_report(summaries, args.split, args.repeats, timestamp, args.temperature, cases)
        treated = "phase_b" if "phase_b" in args.arms else "no_key_source"
        if "phase_a" in args.arms and treated in args.arms:
            raw = json.loads(cases_path.read_text(encoding="utf-8"))
            unseen = {c["case_id"] for c in raw if c.get("gene_and_disease_in_earlier_benchmark") is False}
            comparison = {field: paired_difference(rows, treated, "phase_a", field, args.seed) for field in ("appropriate", "unsafe", "over_abstained")}
            comparison["appropriate_unseen_cases"] = paired_difference([r for r in rows if r["case_id"] in unseen], treated, "phase_a", "appropriate", args.seed)
            (output / "comparison.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")
            report += "\n## Phase B against phase A, paired by case\n\n" + "\n".join(
                f"- {name.replace('_', ' ')}: {d['estimate'] * 100:+.1f} points (95% interval {d['low'] * 100:+.1f} to {d['high'] * 100:+.1f}), {d['cases']} cases"
                for name, d in comparison.items() if d) + "\n"
        (output / "report.md").write_text(report, encoding="utf-8")
        print(f"Wrote results to {output}.")
        return 0

    cases = [ClinicalEvaluationCase.model_validate(c) for c in json.loads(args.cases.read_text(encoding="utf-8"))]
    if args.limit:
        cases = cases[:args.limit]

    def run(provider: str, model: str, case: ClinicalEvaluationCase) -> EvidenceDagResult:
        os.environ[f"PERSEPHONE_{provider.upper()}_MODEL"] = model
        return EvidencePipeline(provider=provider, model=model).run(profile_for(case), case.proposed_drug_or_query)

    rows = run_evaluation(cases, models, args.repeats, run)
    summaries = summarise(rows, args.seed)
    timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "responses.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (args.output / "summary.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")
    (args.output / "report.md").write_text(render_report(summaries, args.repeats, args.cases, timestamp, args.temperature), encoding="utf-8")
    print(f"Wrote results for {len(models)} model(s) to {args.output}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
