#!/usr/bin/env python3
"""
scripts/benchmark_gtex.py

Fits both pipeline bridges, keeps the genes they agree on, then tests whether GTEx normals can stand in
for real ones. Cancers with TCGA normals are trained on GTEx only and scored on those TCGA normals.
GTEx models are used in scripts/train_cancer_specialists.py only if this benchmark passes.
"""

import os

for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "2")

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.tumor_intelligence.external_validation import fit_star_bridge
from backend.python.compute.tumor_intelligence.gtex_models import (
    BENCHMARK_TISSUES,
    benchmark_one,
    benchmark_path,
    fit_toil_bridge,
    summarize_benchmark,
    write_robust_genes,
)

METRICS_PATH = ROOT_DIR / "research" / "results" / "gtex_benchmark_metrics.json"


def _run(args):
    code, seed = args
    return benchmark_one(code, seed)


def main():
    parser = argparse.ArgumentParser(description="Test whether GTEx normals can stand in for real normal tissue.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--skip-bridges", action="store_true", help="Reuse fitted bridges")
    args = parser.parse_args()
    progress = lambda message: print(message, flush=True)
    if not args.skip_bridges:
        fit_star_bridge(progress=progress, seed=args.seed)
        fit_toil_bridge(progress=progress, seed=args.seed)
    print(f"Genes agreeing across pipelines: {len(write_robust_genes())}", flush=True)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = []
        for row in pool.map(_run, [(code, args.seed) for code in sorted(BENCHMARK_TISSUES)]):
            print(row, flush=True)
            rows.append(row)
    summary = summarize_benchmark(rows)
    text = json.dumps(summary, indent=1)
    benchmark_path().write_text(text, encoding="utf-8")
    METRICS_PATH.write_text(text, encoding="utf-8")
    print(f"Median real normals called normal: {summary['median_real_normals_called_normal']:.3f}", flush=True)
    print(f"Median tumors called tumor: {summary['median_tumors_called_tumor']:.3f}", flush=True)
    print(f"Benchmark passes: {summary['passes']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
