#!/usr/bin/env python3
"""
scripts/validate_outcome_models.py

The one test of the locked survival signatures, on PCAWG donors they have not seen. The design is fixed in
research/preregistration/outcome_v2.md. It stops if the design or the models changed after locking, and each run
is added to a ledger.

    python scripts/validate_outcome_models.py
"""

import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from train_cancer_typer import file_hash
from train_outcome_models import PREREGISTRATION
from validate_cancer_typer import download

from backend.python.compute.tumor_intelligence.cancer_models import concordance, concordance_counts, paired_concordance_bootstrap
from backend.python.compute.tumor_intelligence.cancer_trainer import SPECIALIST_DIR
from backend.python.compute.tumor_intelligence.cancer_typer import TEST_DATA_DIR
from backend.python.compute.tumor_intelligence.external_validation import (
    aligned,
    atlas_synonyms,
    bridge_path,
    clinical_risk,
    gene_symbol_map,
    linear_risk,
    to_gene_matrix,
)
from backend.python.compute.tumor_intelligence.genomic_data import ensure_source
from backend.python.compute.tumor_intelligence.outcome_v2 import MIN_TEST_EVENTS, OUTCOME_DIR, age_risk, outcome_features_for, signature_risk

PCAWG_HUB = "https://pcawg-hub.s3.us-east-1.amazonaws.com/download"
DONOR_MATRIX = "tophat_star_fpkm_uq.v2_aliquot_gl.donor.log"
COHORTS = {"LIRI-JP": "LIHC", "PACA-AU": "PAAD", "OV-AU": "OV", "RECA-EU": "KIRC"}
LEDGER = OUTCOME_DIR / "test_run_ledger.jsonl"
REPORT_PATH = ROOT_DIR / "research" / "results" / "outcome_v2_report.md"
METRICS_PATH = ROOT_DIR / "research" / "results" / "outcome_v2_metrics.json"
BOOTSTRAPS = 2000


def survival_columns(clinical: pd.DataFrame) -> pd.DataFrame:
    """Event from vital status. Time is survival time for the deceased, otherwise the later of the two time fields."""
    table = clinical.copy()
    survival = pd.to_numeric(table["donor_survival_time"], errors="coerce")
    follow_up = pd.to_numeric(table["donor_interval_of_last_followup"], errors="coerce")
    event = (table["donor_vital_status"] == "deceased").astype(int)
    table["event"] = event
    table["time"] = survival.where(event == 1, pd.concat([survival, follow_up], axis=1).max(axis=1))
    table["age"] = pd.to_numeric(table["donor_age_at_diagnosis"], errors="coerce")
    return table


def mean_gain_interval(sets: List[Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]], seed: int) -> Dict[str, float]:
    """Mean gain across cohorts, with donors resampled within each cohort."""
    prepared = []
    for time, event, risk, reference in sets:
        fold = np.zeros(len(time), dtype=int)
        comparable, concordant = concordance_counts(time, event, risk, fold)
        _, concordant_reference = concordance_counts(time, event, reference, fold)
        prepared.append((comparable, concordant, concordant_reference))

    def gain(weights: List[np.ndarray]) -> float:
        values = []
        for (comparable, concordant, reference), weight in zip(prepared, weights):
            total = weight @ comparable @ weight
            values.append(float((weight @ concordant @ weight - weight @ reference @ weight) / total) if total else 0.0)
        return float(np.mean(values))

    generator = np.random.default_rng(seed)
    estimate = gain([np.ones(len(p[0]), dtype=np.float32) for p in prepared])
    draws = [gain([np.bincount(generator.integers(0, len(p[0]), len(p[0])), minlength=len(p[0])).astype(np.float32) for p in prepared]) for _ in range(BOOTSTRAPS)]
    return {"estimate": estimate, "low": float(np.percentile(draws, 2.5)), "high": float(np.percentile(draws, 97.5))}


def _signed(value: float) -> str:
    return f"{value:+.3f}"


def render(m: Dict) -> str:
    new, old = m["signature_mean_gain"], m["current_mean_gain"]
    lines = [
        "# Outcome Models v2: Survival Test",
        "",
        f"- **Run (UTC):** `{m['run_utc']}`",
        f"- **Runs of this test so far:** {m['test_runs']}",
        f"- **Model:** `{m['config']}`",
        "- **Design, fixed before testing:** `research/preregistration/outcome_v2.md`",
        "",
        "> Research use only, not a prognosis for an individual. These cohorts have no consistent stage field, so this tests gain over age, not over stage. No clinician reviewed these results.",
        "",
        "## Result",
        "",
    ]
    if new is None:
        lines.append("No cohort had enough deaths to score.")
    else:
        lines += [
            f"Mean gain in concordance over age alone, across {len(m['scored'])} cohorts: **{_signed(new['estimate'])}** (95% CI {_signed(new['low'])} to {_signed(new['high'])}). "
            + ("The signature adds value by the fixed rule." if new["low"] > 0 else "This does not meet the fixed rule for adding value."),
            "",
            f"Current genomic models, scored the same way: {_signed(old['estimate'])} (95% CI {_signed(old['low'])} to {_signed(old['high'])}).",
        ]
    lines += [
        "",
        "| Cancer | Cohort | Donors / deaths | Age alone C | Signature C | Gain (95% CI) | Replicated | Current genomic gain (95% CI) | Current replicated |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for row in m["scored"]:
        lines.append(
            f"| {row['cancer']} | {row['cohort']} | {row['donors']} / {row['deaths']} | {row['age_c']:.3f} | {row['signature_c']:.3f} | "
            f"{_signed(row['gain'])} ({_signed(row['gain_ci'][0])}, {_signed(row['gain_ci'][1])}) | {'Yes' if row['replicated'] else 'No'} | "
            + (f"{_signed(row['current_gain'])} ({_signed(row['current_ci'][0])}, {_signed(row['current_ci'][1])}) | {'Yes' if row['current_replicated'] else 'No'} |" if row["current_gain"] is not None else "No model | - |")
        )
    if m["not_scored"]:
        lines += ["", "Too few deaths or no model: " + ", ".join(f"{r['cohort']} ({r['reason']})" for r in m["not_scored"]) + "."]
    relapse = m.get("relapse")
    if relapse:
        lines += ["", "## Relapse from Cycle 1: exploratory", "", f"These {relapse['patients']} patients ({relapse['relapses']} relapses) were seen before this analysis and there is no untouched cohort, so this is not a validation. Leave-one-out estimates run low with so few relapses, so compare rows rather than reading them as the true AUROC.", "",
                  "| Features | Leave-one-out AUROC | Difference from nadir (95% CI) | Bruchovsky to Shaw | Shaw to Bruchovsky |", "| :--- | :--- | :--- | :--- | :--- |"]
        for row in relapse["candidates"].values():
            d = row.get("difference_from_nadir")
            cross = row["between_cohorts"]
            lines.append(f"| {', '.join(row['features'])} | {row['auroc']:.3f} | {(_signed(d['estimate']) + ' (' + _signed(d['low']) + ', ' + _signed(d['high']) + ')') if d else 'Baseline'} | {cross.get('Bruchovsky_et_al to Shaw_et_al', float('nan')):.3f} | {cross.get('Shaw_et_al to Bruchovsky_et_al', float('nan')):.3f} |")
        lines += ["", "No candidate beat nadir alone, so nadir stays the reference. The intensity floor did not beat nadir either, so the app no longer shows the intensity index or its band."]
    lines += ["", "## What this does not show", "", "This tests a small number of cohorts against age alone, in a different RNA-seq pipeline. A gain here could reflect stage rather than biology. It does not show a model helps any individual patient.", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the one test of the locked survival signatures.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeat-look", action="store_true", help="Run again after an earlier test. The report will show it.")
    args = parser.parse_args()

    lock_path = OUTCOME_DIR / "lock.json"
    if not lock_path.exists():
        print("The models are not locked. Run scripts/train_outcome_models.py first.")
        return 2
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if file_hash(PREREGISTRATION) != lock["preregistration_sha256"] or file_hash(OUTCOME_DIR / "outcome_models.joblib") != lock["model_sha256"]:
        print("The design or the models changed after locking, so this would not be the test that was designed.")
        return 2
    previous = len(LEDGER.read_text(encoding="utf-8").splitlines()) if LEDGER.exists() else 0
    if previous and not args.repeat_look:
        print(f"This test has already run {previous} time(s). A second look needs --repeat-look, and it will be recorded.")
        return 2

    artifact = joblib.load(OUTCOME_DIR / "outcome_models.joblib")
    bridge = joblib.load(bridge_path(SPECIALIST_DIR))
    probe = pd.read_csv(ensure_source("gdc_probemap"), sep="\t")
    mapping = gene_symbol_map(probe, bridge.genes, atlas_synonyms())
    stripped = {gene: [row.split(".")[0] for row in rows] for gene, rows in mapping.items()}
    wanted = {row for rows in stripped.values() for row in rows}
    position = {gene: i for i, gene in enumerate(bridge.genes)}
    new_columns = [position[g] for g in artifact["genes"]]

    clinical = pd.read_csv(download(f"{PCAWG_HUB}/pcawg_donor_clinical_August2016_v9", TEST_DATA_DIR / "pcawg_donor_clinical"), sep="\t", low_memory=False)
    codes = pd.read_csv(download(f"{PCAWG_HUB}/project_code_donor", TEST_DATA_DIR / "project_code_donor"), sep="\t").set_index("icgc_donor_id")["dcc_project_code"]
    clinical = survival_columns(clinical).set_index("icgc_donor_id")
    clinical["project"] = codes.reindex(clinical.index)

    print("Loading the PCAWG donor matrix", flush=True)
    path = download(f"{PCAWG_HUB}/{DONOR_MATRIX}", TEST_DATA_DIR / "pcawg_donor_fpkm_uq.tsv")
    with open(path, encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")
    usable = [d for d in header[1:] if clinical["project"].get(d) in COHORTS and clinical["time"].get(d, 0) > 0]
    frames = []
    for chunk in pd.read_csv(path, sep="\t", usecols=[header[0], *usable], index_col=0, chunksize=2000, dtype={d: np.float32 for d in usable}):
        chunk.index = chunk.index.astype(str).str.split(".").str[0]
        chosen = chunk[chunk.index.isin(wanted)]
        if len(chosen):
            frames.append(chosen)
    frame = pd.concat(frames)
    frame = frame[~frame.index.duplicated()][usable]
    raw = to_gene_matrix(frame, bridge.genes, stripped)
    del frame, frames
    table = clinical.loc[usable]

    scored, not_scored, new_sets, old_sets = [], [], [], []
    for project, code in COHORTS.items():
        rows = (table["project"] == project).values
        donors, deaths = int(rows.sum()), int(table["event"].values[rows].sum())
        if deaths < MIN_TEST_EVENTS:
            not_scored.append({"cohort": project, "reason": f"{deaths} deaths"})
            continue
        if code not in artifact["models"]:
            not_scored.append({"cohort": project, "reason": "no model"})
            continue
        time, event, age = table["time"].values[rows].astype(float), table["event"].values[rows].astype(int), table["age"].values[rows].astype(float)
        entry = artifact["models"][code]
        features = outcome_features_for(raw[rows][:, new_columns], artifact["transform"])
        risk = signature_risk(entry["signature"], features, age)
        reference = age_risk(entry["age"], age)
        fold = np.zeros(len(time), dtype=int)
        paired = paired_concordance_bootstrap(time, event, risk, reference, fold, args.seed)
        new_sets.append((time, event, risk, reference))
        row = {"cancer": code, "cohort": project, "donors": donors, "deaths": deaths, "age_c": concordance(time, event, reference), "signature_c": concordance(time, event, risk),
               "gain": concordance(time, event, risk) - concordance(time, event, reference), "gain_ci": paired["delta_ci95"], "replicated": bool(paired["delta_ci95"][0] > 0),
               "current_gain": None, "current_ci": None, "current_replicated": None}

        specialist = joblib.load(SPECIALIST_DIR / f"{code}.joblib")
        section = specialist["outcome"]
        if section["status"] == "trained":
            frame_rows = pd.DataFrame({"age": age})
            X = aligned(bridge, raw[rows], specialist["genes"], specialist["reference"]["map"].mean)
            current = linear_risk(section["genomic_model"], frame_rows, X)
            base = clinical_risk(section["clinical_model"], frame_rows)
            old = paired_concordance_bootstrap(time, event, current, base, fold, args.seed)
            old_sets.append((time, event, current, base))
            row.update(current_gain=concordance(time, event, current) - concordance(time, event, base), current_ci=old["delta_ci95"], current_replicated=bool(old["delta_ci95"][0] > 0))
        scored.append(row)

    OUTCOME_DIR.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps({"utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "model_sha256": lock["model_sha256"]}) + "\n")

    metrics = {
        "run_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "test_runs": previous + 1, "config": artifact["config"],
        "selection_scores": artifact["selection_scores"], "scored": scored, "not_scored": not_scored,
        "signature_mean_gain": mean_gain_interval(new_sets, args.seed) if new_sets else None,
        "current_mean_gain": mean_gain_interval(old_sets, args.seed) if old_sets else None,
    }
    METRICS_PATH.write_text(json.dumps(metrics, indent=1, default=float), encoding="utf-8")
    REPORT_PATH.write_text(render(metrics), encoding="utf-8", newline="\n")
    print(f"Wrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
