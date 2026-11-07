#!/usr/bin/env python3
"""
scripts/benchmark_latency.py

Measures how long the main requests take, in-process, and where the evidence pipeline spends its time. Each
scenario runs in its own process, so its first call includes loading models and data, as a fresh server would.
Network sources are live on a cold cache and then cached, so those numbers depend on the connection that day.

    python scripts/benchmark_latency.py --label before
    python scripts/benchmark_latency.py --label after --model ollama:llama3:8b
"""

import argparse
import datetime
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

RESULTS = ROOT_DIR / "research" / "results" / "latency"
HEALTHY = {"eGFR": 75.0, "AST_ALT_xULN": 1.0, "bilirubin_xULN": 0.8, "ANC": 2400, "platelets": 210000, "QTc": 420}
PATIENT = {"id": "latency-example", "cancer_type": "Non-Small Cell Lung Cancer", "stage": "Stage IV", "variants": ["EGFR L858R"], "labs": HEALTHY}
EVIDENCE_CASES = 10
MODEL_CASES = 5


def summary(times: List[float]) -> Dict[str, float]:
    values = np.array(times)
    return {"n": int(len(values)), "p50_ms": round(float(np.percentile(values, 50)), 1), "p95_ms": round(float(np.percentile(values, 95)), 1),
            "max_ms": round(float(values.max()), 1)}


def timed(call: Callable[[], object], repeats: int) -> Dict:
    times = []
    for _ in range(repeats):
        started = time.perf_counter()
        call()
        times.append((time.perf_counter() - started) * 1000)
    return {"first_call_ms": round(times[0], 1), "later_calls": summary(times[1:]) if len(times) > 1 else None}


def no_model():
    from unittest.mock import patch
    return patch("backend.python.compute.ai_runtime.router.router.ModelRouter.route_by_capability", return_value=(None, None))


def scenario_os_pipeline() -> Dict:
    from backend.python.compute.os.kernel import PersephoneKernel
    with no_model():
        return timed(lambda: PersephoneKernel().run_case_pipeline({"patient": PATIENT}), 20)


def scenario_safety() -> Dict:
    from backend.python.compute.governance.registry import GovernanceRegistry
    return timed(lambda: GovernanceRegistry.evaluate_safety(PATIENT, "Osimertinib"), 50)


def scenario_cancer_score() -> Dict:
    from backend.python.compute.tumor_intelligence.cancer_registry import CancerSpecialistRegistry
    from backend.python.compute.tumor_intelligence.genomic_data import load_expression, sample_type
    expression = load_expression("KIRC")
    index = next(i for i, b in enumerate(expression.samples) if sample_type(b) == "01")
    profile = {g: float(v) for g, v in zip(expression.genes, expression.values[index]) if np.isfinite(v)}
    payload = {"cancerType": "KIRC", "expression": profile, "clinical": {"age": 60, "stage": 2}}
    return timed(lambda: CancerSpecialistRegistry.score(payload), 10)


def scenario_simulate() -> Dict:
    from backend.python.compute.tumor_intelligence.registry import TumorIntelligenceRegistry
    visits = [{"day": d * 28.0, "psa": p, "onTreatment": True} for d, p in enumerate([20, 10, 5, 2.5, 1.5, 1.0, 0.8, 0.9])]
    return timed(lambda: TumorIntelligenceRegistry.simulate({"indication": "prostate_ias", "visits": visits}), 10)


def _evidence_cases(count: int):
    from evaluate_llm_gate import profile_for
    from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase
    cases = json.loads((ROOT_DIR / "tests" / "ai_eval" / "cases.json").read_text(encoding="utf-8"))[:count]
    return [(profile_for(ClinicalEvaluationCase.model_validate(c)), c["proposed_drug_or_query"]) for c in cases]


def _evidence_runs(cache_dir: Path, generate, provider, count: int) -> Dict:
    from backend.python.compute.evidence_rag.pipeline import EvidencePipeline
    from backend.python.compute.evidence_rag.sources import EvidenceSources
    totals, nodes = [], {}
    for profile, focus in _evidence_cases(count):
        pipeline = EvidencePipeline(sources=EvidenceSources(cache_dir=cache_dir), provider=provider)
        if generate is None:
            pipeline.generate = None
        started = time.perf_counter()
        result = pipeline.run(profile, focus)
        totals.append((time.perf_counter() - started) * 1000)
        for step in result.trace:
            if step.status != "SKIPPED":
                nodes.setdefault(step.node, []).append(step.elapsed_ms)
    return {"total": summary(totals), "steps": {name: summary(values) for name, values in nodes.items()}}


def scenario_evidence() -> Dict:
    with tempfile.TemporaryDirectory() as folder:
        cold = _evidence_runs(Path(folder), None, None, EVIDENCE_CASES)
        warm = _evidence_runs(Path(folder), None, None, EVIDENCE_CASES)
    return {"cold_cache": cold, "warm_cache": warm}


def scenario_evidence_model() -> Dict:
    provider, model = os.environ["LATENCY_MODEL"].split(":", 1)
    os.environ[f"PERSEPHONE_{provider.upper()}_MODEL"] = model
    from backend.python.compute.evidence_rag.sources import CACHE_DIR
    return {"warm_cache": _evidence_runs(CACHE_DIR, True, provider, MODEL_CASES), "model": os.environ["LATENCY_MODEL"]}


SCENARIOS = {
    "os_pipeline": scenario_os_pipeline,
    "safety_rules": scenario_safety,
    "cancer_specialist_score": scenario_cancer_score,
    "psa_simulation": scenario_simulate,
    "evidence_pipeline_no_model": scenario_evidence,
    "evidence_pipeline_with_model": scenario_evidence_model,
}


def render(label: str, results: Dict) -> str:
    lines = [f"# Latency: {label}", "", f"- **Run (UTC):** `{results['run_utc']}`", "- **Where:** one laptop, in-process, so web server time is not included",
             "- **First call:** a fresh process, so it includes loading models and data", "", "| Request | First call | p50 after | p95 after | Calls |", "| :--- | :--- | :--- | :--- | :--- |"]
    for name, value in results["scenarios"].items():
        if "later_calls" in value:
            later = value["later_calls"]
            lines.append(f"| {name} | {value['first_call_ms']:.0f} ms | {later['p50_ms']:.1f} ms | {later['p95_ms']:.1f} ms | {later['n'] + 1} |")
    for name, value in results["scenarios"].items():
        for cache in ("cold_cache", "warm_cache"):
            if cache not in value:
                continue
            block = value[cache]
            lines += ["", f"## {name}, {cache.replace('_', ' ')}", "", f"Whole run: p50 {block['total']['p50_ms']:.0f} ms, p95 {block['total']['p95_ms']:.0f} ms, over {block['total']['n']} cases.", "",
                      "| Step | p50 | p95 |", "| :--- | :--- | :--- |"]
            lines += [f"| {step} | {s['p50_ms']:.1f} ms | {s['p95_ms']:.1f} ms |" for step, s in block["steps"].items()]
    lines += ["", "Network and model times vary from run to run, so compare large differences only.", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure request latency.")
    parser.add_argument("--label", required=True)
    parser.add_argument("--model", default=None, help="provider:model, to also time the model step")
    parser.add_argument("--only", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.only:
        print(json.dumps(SCENARIOS[args.only]()))
        return 0

    results = {"run_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "scenarios": {}}
    for name in SCENARIOS:
        if name == "evidence_pipeline_with_model" and not args.model:
            continue
        print(f"Measuring {name}", flush=True)
        env = {**os.environ, "PYTHONPATH": str(ROOT_DIR), "PYTHONIOENCODING": "utf-8", **({"LATENCY_MODEL": args.model} if args.model else {})}
        out = subprocess.run([sys.executable, __file__, "--label", args.label, "--only", name], capture_output=True, text=True, env=env, cwd=ROOT_DIR, encoding="utf-8")
        if out.returncode != 0:
            print(out.stderr[-2000:])
            return 1
        results["scenarios"][name] = json.loads(out.stdout.strip().splitlines()[-1])

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{args.label}.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    (RESULTS / f"{args.label}.md").write_text(render(args.label, results), encoding="utf-8", newline="\n")
    print(f"Wrote {RESULTS / (args.label + '.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
