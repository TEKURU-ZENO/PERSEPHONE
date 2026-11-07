#!/usr/bin/env python3
"""
scripts/measure_typer_gate.py

Measures two things about the newer cancer type model on STAR input, without touching its test cohorts:

1. How often the app's type gate (declared cancer below 5%) refuses a real tumor of that cancer.
2. A familiarity limit: the 99th percentile of the model's reconstruction residual on its TCGA training tumors.
   A sample above it is unlike what the model learned from.

The final model was fitted on TCGA alone, so the other GDC cohorts in its training cache (CPTAC, BeatAML and
others) are outside data for it, from other pipelines. They were used only to choose the model's settings,
never to fit it. Writes research/results/typer_gate_metrics.json, which the app reads.

    python scripts/measure_typer_gate.py
"""

import collections
import datetime
import json
import sys
from pathlib import Path

import joblib
import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.tumor_intelligence.cancer_router import GATE_MIN_PROBABILITY
from backend.python.compute.tumor_intelligence.cancer_typer import TCGA, TUMOR, TYPER_DIR, load_cache, typer_probabilities

OUTPUT = ROOT_DIR / "research" / "results" / "typer_gate_metrics.json"
FAMILIARITY_PERCENTILE = 99
CHUNK = 2000
COLORECTAL = ("COAD", "READ")


def declared_probability(probabilities: np.ndarray, classes, label: str) -> float:
    """COAD and READ are scored together, because the model cannot tell them apart and treatment rarely depends on it."""
    index = {c: i for i, c in enumerate(classes)}
    if label in COLORECTAL:
        return float(sum(probabilities[index[c]] for c in COLORECTAL))
    return float(probabilities[index[label]])


def main() -> int:
    artifact = joblib.load(TYPER_DIR / "typer.joblib")
    log, _, meta = load_cache()
    cohorts, tissues, labels = np.array(meta["cohorts"]), np.array(meta["tissues"]), np.array(meta["labels"])
    genome, columns = artifact["genome"], artifact["columns"]

    def residuals(rows):
        return np.concatenate([genome.residual(np.asarray(log[rows[i:i + CHUNK]], dtype=np.float32)[:, columns]) for i in range(0, len(rows), CHUNK)])

    training = np.where((cohorts == TCGA) & (tissues == TUMOR))[0]
    outside = np.where((cohorts != TCGA) & (tissues == TUMOR))[0]
    limit = float(np.percentile(residuals(training), FAMILIARITY_PERCENTILE))
    outside_residual = residuals(outside)
    probabilities = typer_probabilities(artifact, np.asarray(log[outside], dtype=np.float32))
    classes = artifact["classes"]
    top = [classes[i] for i in probabilities.argmax(axis=1)]

    groups = collections.defaultdict(list)
    for k, row in enumerate(outside):
        refused = declared_probability(probabilities[k], classes, labels[row]) < GATE_MIN_PROBABILITY
        groups[labels[row]].append((refused, outside_residual[k] > limit, top[k] == labels[row] or (labels[row] in COLORECTAL and top[k] in COLORECTAL), cohorts[row]))

    per_cancer = {}
    for cancer, values in sorted(groups.items()):
        refused, unfamiliar, correct, which = zip(*values)
        per_cancer[cancer] = {"tumors": len(values), "cohorts": sorted(set(which)), "gate_refused": round(float(np.mean(refused)), 4),
                              "unfamiliar": round(float(np.mean(unfamiliar)), 4), "top_choice_correct": round(float(np.mean(correct)), 4)}
    flagged = outside_residual > limit
    all_correct = np.array([c for v in groups.values() for _, _, c, _ in v])
    all_flagged = np.array([u for v in groups.values() for _, u, _, _ in v])
    result = {
        "run_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "model_config": artifact["config"],
        "gate_min_probability": GATE_MIN_PROBABILITY,
        "familiarity_limit": round(limit, 4),
        "familiarity_percentile": FAMILIARITY_PERCENTILE,
        "outside_tumors": int(len(outside)),
        "gate_refused": round(float(np.mean([r for v in groups.values() for r, _, _, _ in v])), 4),
        "unfamiliar": round(float(flagged.mean()), 4),
        "error_when_familiar": round(float(1 - all_correct[~all_flagged].mean()), 4),
        "error_when_unfamiliar": round(float(1 - all_correct[all_flagged].mean()), 4) if all_flagged.any() else None,
        "per_cancer": per_cancer,
        "notice": "Measured on GDC cohorts outside TCGA that the final model was not fitted on. Not a test of the model.",
    }
    OUTPUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "per_cancer"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
