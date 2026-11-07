#!/usr/bin/env python3
"""
scripts/train_outcome_models.py

Runs the exploratory relapse comparison, then trains and locks the survival signatures for their one test. The
choices are fixed in research/preregistration/outcome_v2.md, and it reads no fresh cohort.

    python scripts/train_outcome_models.py
"""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from train_cancer_typer import file_hash

from backend.python.compute.tumor_intelligence import trainer
from backend.python.compute.tumor_intelligence.outcome_v2 import OUTCOME_DIR, compare_relapse_features, cycle1_features, train_outcome_models

PREREGISTRATION = ROOT_DIR / "research" / "preregistration" / "outcome_v2.md"
RELAPSE_PATH = ROOT_DIR / "research" / "results" / "relapse_features_exploratory.json"


def relapse_table() -> pd.DataFrame:
    directory = trainer.ensure_ias_dataset(None)
    labels = trainer.load_ias_relapse_labels(directory)
    rows = []
    for series in trainer.load_ias_cohort(directory):
        label = labels.get(series.cohort, {}).get(series.patient_id)
        if label is None:
            continue
        first = series.cycle == 1
        if (~pd.isna(series.psa[first])).sum() < 2:
            continue
        rows.append({"cohort": series.cohort, "patient": series.patient_id, "relapsed": bool(label), **cycle1_features(series.days[first], series.psa[first])})
    return pd.DataFrame(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Train and lock the outcome models.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    lock = OUTCOME_DIR / "lock.json"
    if lock.exists():
        print(f"{lock} exists, so these models are locked. Retraining would mean a new test is needed.")
        return 2

    results = compare_relapse_features(relapse_table(), args.seed)
    RELAPSE_PATH.write_text(json.dumps({"status": "exploratory, not a validation", **results}, indent=1), encoding="utf-8")
    print(json.dumps(results, indent=1), flush=True)

    artifact = train_outcome_models(args.seed, progress=lambda text: print(text, flush=True))
    lock.write_text(json.dumps({
        "preregistration_sha256": file_hash(PREREGISTRATION),
        "model_sha256": file_hash(OUTCOME_DIR / "outcome_models.joblib"),
        "locked_at": artifact["trained_at"],
    }, indent=1), encoding="utf-8")
    best = sorted(artifact["selection_scores"].items(), key=lambda item: -item[1])[:5]
    print(json.dumps({"config": artifact["config"], "top": best, "tcga_gain": artifact["tcga_gain_mean"], "outside_gain": artifact["outside_gain_mean"],
                      "outside_cancers": artifact["outside_cancers_in_selection"], "cancers": list(artifact["models"])}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
