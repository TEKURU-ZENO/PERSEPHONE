#!/usr/bin/env python3
"""
scripts/validate_tissue_models.py

The one test of the locked tumor vs normal models, against the current specialists. Cohorts are fixed in
research/preregistration/tumor_normal_v2.md. It stops if the design or the models changed after locking,
and each run is added to a ledger.

    python scripts/validate_tissue_models.py
"""

import argparse
import datetime
import gzip
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from train_cancer_typer import file_hash
from train_tissue_models import PREREGISTRATION
from validate_cancer_typer import load_gdc, load_pcawg

from backend.python.compute.tumor_intelligence.cancer_trainer import SPECIALIST_DIR
from backend.python.compute.tumor_intelligence.external_validation import (
    aligned,
    atlas_synonyms,
    bridge_path,
    gene_symbol_map,
    load_external_cohort,
    read_tpm_matrix,
    to_gene_matrix,
)
from backend.python.compute.tumor_intelligence.genomic_data import ensure_source
from backend.python.compute.tumor_intelligence.malignancy_model import _call
from backend.python.compute.tumor_intelligence.tissue_calibration import TISSUE_DIR, is_calibration_patient, score_samples

LEDGER = TISSUE_DIR / "test_run_ledger.jsonl"
REPORT_PATH = ROOT_DIR / "research" / "results" / "tumor_normal_v2_report.md"
METRICS_PATH = ROOT_DIR / "research" / "results" / "tumor_normal_v2_metrics.json"
BOOTSTRAPS = 2000
FRESH = {"PCAWG RECA-EU": "KIRC", "PCAWG LIRI-JP": "LIHC"}
TISSUE_PROJECTS = {"LIRI-JP": "LIHC", "RECA-EU": "KIRC"}
HELD_OUT_CANCERS = ("HNSC", "KIRC", "LUAD", "LUSC", "UCEC")
TUMOR_ONLY = {"CMI-MBC": "BRCA", "CMI-MPC": "PRAD", "CDDP_EAGLE-1": "LUAD"}
MIN_AUROC, MIN_RATE = 0.95, 0.90


def current_calls(specialist: Dict, bridge, raw: np.ndarray) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    section = specialist["tumor_vs_normal"]
    if section["status"] != "trained":
        return None
    model = section["model"]
    X = aligned(bridge, raw, specialist["genes"], specialist["reference"]["map"].mean)
    logit = model["intercept"] + ((X - model["mean"]) / model["std"]) @ model["weights"]
    probability = 1.0 / (1.0 + np.exp(-logit))
    return probability, _call(probability, model["thresholds"])


def summary(y: np.ndarray, probability: np.ndarray, calls: np.ndarray) -> Dict:
    has_both = bool((y == 1).any() and (y == 0).any())
    tumor = float(np.mean(calls[y == 1] == "MALIGNANT")) if (y == 1).any() else None
    normal = float(np.mean(calls[y == 0] == "BENIGN")) if (y == 0).any() else None
    auroc = float(roc_auc_score(y, probability)) if has_both else None
    return {
        "n_tumor": int((y == 1).sum()), "n_normal": int((y == 0).sum()), "auroc": auroc,
        "tumors_called_tumor": tumor, "normals_called_normal": normal,
        "balanced": (tumor + normal) / 2 if has_both else None,
        "tumors_called_normal": float(np.mean(calls[y == 1] == "BENIGN")) if (y == 1).any() else None,
        "normals_called_tumor": float(np.mean(calls[y == 0] == "MALIGNANT")) if (y == 0).any() else None,
        "meets_criteria": bool(auroc >= MIN_AUROC and tumor >= MIN_RATE and normal >= MIN_RATE) if has_both else None,
    }


def correct(y: np.ndarray, calls: np.ndarray) -> np.ndarray:
    return np.where(y == 1, calls == "MALIGNANT", calls == "BENIGN").astype(float)


def paired_difference(sets: List[Tuple[np.ndarray, np.ndarray, np.ndarray]], seed: int) -> Dict[str, float]:
    """New minus current mean balanced call rate, resampling samples within each cohort and tissue type."""
    generator = np.random.default_rng(seed)

    def balanced(y, right):
        return (right[y == 1].mean() + right[y == 0].mean()) / 2

    def statistic(pick: bool) -> float:
        total = []
        for y, new_right, old_right in sets:
            if pick:
                rows = np.concatenate([generator.choice(np.where(y == k)[0], int((y == k).sum())) for k in (0, 1)])
            else:
                rows = np.arange(len(y))
            total.append(balanced(y[rows], new_right[rows]) - balanced(y[rows], old_right[rows]))
        return float(np.mean(total))

    values = [statistic(True) for _ in range(BOOTSTRAPS)]
    return {"estimate": statistic(False), "low": float(np.percentile(values, 2.5)), "high": float(np.percentile(values, 97.5))}


def _percent(value: Optional[float]) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def _row(label: str, new: Dict, old: Optional[Dict]) -> str:
    old = old or {}
    verdict = lambda v: "-" if v is None else ("Yes" if v else "No")
    return (f"| {label} | {new['n_tumor']} / {new['n_normal']} | {_percent(new['tumors_called_tumor'])} | {_percent(old.get('tumors_called_tumor'))} | "
            f"{_percent(new['normals_called_normal'])} | {_percent(old.get('normals_called_normal'))} | "
            f"{'-' if new['auroc'] is None else format(new['auroc'], '.3f')} | {verdict(new['meets_criteria'])} | {verdict(old.get('meets_criteria'))} |")


HEADER = ["| Cancer | Tumors / normals | Tumors called tumor, new | Current | Normals called normal, new | Current | New AUROC | New met criteria | Current met criteria |",
          "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]


def render(m: Dict) -> str:
    d = m["difference"]
    lines = [
        "# Tumor vs Normal v2: Test",
        "",
        f"- **Run (UTC):** `{m['run_utc']}`",
        f"- **Runs of this test so far:** {m['test_runs']}",
        f"- **Model:** {m['transform']} input, thresholds at a {m['rate'] * 100:.0f}% target rate",
        "- **Design, fixed before testing:** `research/preregistration/tumor_normal_v2.md`",
        "",
        "> Research use only. Adjacent normal tissue is not healthy tissue, and this says nothing about telling cancer from benign disease. No clinician reviewed these results.",
        "",
        "## Primary result",
        "",
        f"Fresh cohorts, two cancers. Difference in mean balanced call rate, new minus current: **{d['estimate'] * 100:+.1f} points** (95% CI {d['low'] * 100:+.1f} to {d['high'] * 100:+.1f}). {'The new models are better by the fixed rule.' if d['low'] > 0 else 'This does not meet the fixed rule for better.'}",
        "",
        *HEADER,
    ]
    for label, row in m["fresh"].items():
        lines.append(_row(label, row["new"], row["current"]))
    lines += ["", "## CPTAC-3 held-out half", "", "These patients were scored by the current model in the first external test, so this is not a fresh cohort.", "", *HEADER]
    for label, row in m["held_out"].items():
        lines.append(_row(label, row["new"], row["current"]))
    lines += ["", "## Tumors only", "", "These cohorts have no normal samples, so they say nothing about false tumor calls.", "", *HEADER]
    for label, row in m["tumor_only"].items():
        lines.append(_row(label, row["new"], row["current"]))
    lines += ["", "## Where thresholds came from", ""]
    lines += [f"- {code}: {source}" for code, source in m["threshold_sources"].items()]
    lines += ["", "## What this does not show", "", "The primary result rests on two cancers and one pipeline, because few outside cohorts include normal tissue. Cancers without enough TCGA normals have no new model.", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the one test of the locked tumor vs normal models.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeat-look", action="store_true", help="Run again after an earlier test. The report will show it.")
    args = parser.parse_args()

    lock_path = TISSUE_DIR / "lock.json"
    if not lock_path.exists():
        print("The models are not locked. Run scripts/train_tissue_models.py first.")
        return 2
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if file_hash(PREREGISTRATION) != lock["preregistration_sha256"] or file_hash(TISSUE_DIR / "tissue_models.joblib") != lock["model_sha256"]:
        print("The design or the models changed after locking, so this would not be the test that was designed.")
        return 2
    previous = len(LEDGER.read_text(encoding="utf-8").splitlines()) if LEDGER.exists() else 0
    if previous and not args.repeat_look:
        print(f"This test has already run {previous} time(s). A second look needs --repeat-look, and it will be recorded.")
        return 2

    artifact = joblib.load(TISSUE_DIR / "tissue_models.joblib")
    bridge = joblib.load(bridge_path(SPECIALIST_DIR))
    probe = pd.read_csv(ensure_source("gdc_probemap"), sep="\t")
    mapping = gene_symbol_map(probe, bridge.genes, atlas_synonyms())
    position = {gene: i for i, gene in enumerate(bridge.genes)}
    new_columns = [position[g] for g in artifact["genes"]]

    def both(code: str, raw: np.ndarray, y: np.ndarray) -> Tuple[Dict, Optional[Dict], np.ndarray, Optional[np.ndarray]]:
        new_p, new_calls = score_samples(artifact, code, raw[:, new_columns])
        specialist = joblib.load(SPECIALIST_DIR / f"{code}.joblib")
        old = current_calls(specialist, bridge, raw)
        return summary(y, new_p, new_calls), summary(y, old[0], old[1]) if old else None, correct(y, new_calls), correct(y, old[1]) if old else None

    print("Loading fresh cohorts", flush=True)
    table, raw = load_pcawg(bridge.genes, mapping, projects=TISSUE_PROJECTS, include_normals=True)
    fresh: Dict[str, Dict] = {}
    pairs = []
    for cohort, code in FRESH.items():
        rows = (table["cohort"].values == cohort) & (table["kind"].values != "metastatic")
        y = (table["kind"].values[rows] == "primary").astype(int)
        new, old, new_right, old_right = both(code, raw[rows], y)
        fresh[f"{code} ({cohort})"] = {"new": new, "current": old}
        pairs.append((y, new_right, old_right))
    del raw
    difference = paired_difference(pairs, args.seed)

    print("Loading CPTAC-3 held-out half", flush=True)
    cohort = load_external_cohort("CPTAC-3")
    keep = cohort[cohort["cancer"].isin(HELD_OUT_CANCERS) & ~cohort["patient"].astype(str).map(is_calibration_patient)]
    path = ensure_source("ext_expr_CPTAC-3")
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")[1:]
    rows = [i for i, name in enumerate(header) if name in keep.index]
    names, frame = read_tpm_matrix(path, {r for ids in mapping.values() for r in ids}, lambda _: rows)
    values = to_gene_matrix(frame, bridge.genes, mapping)
    del frame
    chosen = keep.loc[names]
    held_out: Dict[str, Dict] = {}
    for code in HELD_OUT_CANCERS:
        subset = chosen["cancer"].values == code
        new, old, _, _ = both(code, values[subset], (chosen["tissue"].values[subset] == "TUMOR").astype(int))
        held_out[code] = {"new": new, "current": old}
    del values

    tumor_only: Dict[str, Dict] = {}
    for project, code in TUMOR_ONLY.items():
        print(f"Loading {project}", flush=True)
        frame_table, values = load_gdc(project, bridge.genes, mapping)
        subset = frame_table["kind"].values == "primary"
        new, old, _, _ = both(code, values[subset], np.ones(int(subset.sum()), dtype=int))
        tumor_only[f"{code} ({project})"] = {"new": new, "current": old}

    TISSUE_DIR.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps({"utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "model_sha256": lock["model_sha256"]}) + "\n")

    metrics = {
        "run_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "test_runs": previous + 1,
        "transform": artifact["transform"], "rate": artifact["rate"], "selection_scores": artifact["selection_scores"],
        "difference": difference, "fresh": fresh, "held_out": held_out, "tumor_only": tumor_only,
        "threshold_sources": {c: m["threshold_source"] for c, m in artifact["models"].items()},
    }
    METRICS_PATH.write_text(json.dumps(metrics, indent=1), encoding="utf-8")
    REPORT_PATH.write_text(render(metrics), encoding="utf-8", newline="\n")
    print(f"Wrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
