#!/usr/bin/env python3
"""
scripts/train_tissue_models.py

Trains the tumor vs normal models and locks them for their one test. The choices it may make are fixed in
research/preregistration/tumor_normal_v2.md, and it reads no test cohort.

    python scripts/train_tissue_models.py
"""

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from train_cancer_typer import file_hash

from backend.python.compute.tumor_intelligence.tissue_calibration import TISSUE_DIR, train_tissue_models

PREREGISTRATION = ROOT_DIR / "research" / "preregistration" / "tumor_normal_v2.md"


def main() -> int:
    parser = argparse.ArgumentParser(description="Train and lock the tumor vs normal models.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    lock = TISSUE_DIR / "lock.json"
    if lock.exists():
        print(f"{lock} exists, so these models are locked. Retraining would mean a new test is needed.")
        return 2
    artifact = train_tissue_models(args.seed, progress=lambda text: print(text, flush=True))
    lock.write_text(json.dumps({
        "preregistration_sha256": file_hash(PREREGISTRATION),
        "model_sha256": file_hash(TISSUE_DIR / "tissue_models.joblib"),
        "locked_at": artifact["trained_at"],
    }, indent=1), encoding="utf-8")
    print(json.dumps({
        "transform": artifact["transform"], "rate": artifact["rate"], "selection_scores": artifact["selection_scores"],
        "threshold_sources": {c: m["threshold_source"] for c, m in artifact["models"].items()},
    }, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
