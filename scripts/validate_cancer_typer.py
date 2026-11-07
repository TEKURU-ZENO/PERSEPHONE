#!/usr/bin/env python3
"""
scripts/validate_cancer_typer.py

The one test of the locked cancer typing model, against the current router, on cohorts neither has seen. The
cohorts and labels are fixed in research/preregistration/cancer_typing_v2.md. It stops if the design or the model
changed after locking, and each run is added to a ledger, so a repeat look cannot go unnoticed.

    python scripts/validate_cancer_typer.py
"""

import argparse
import datetime
import gzip
import json
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from train_cancer_typer import PREREGISTRATION, file_hash

from backend.python.compute.tumor_intelligence.cancer_router import router_path
from backend.python.compute.tumor_intelligence.cancer_trainer import SPECIALIST_DIR
from backend.python.compute.tumor_intelligence.cancer_typer import PCAWG_EXPRESSION, TEST_DATA_DIR, TYPER_DIR, typer_probabilities
from backend.python.compute.tumor_intelligence.external_validation import (
    aligned,
    atlas_synonyms,
    bridge_path,
    gene_symbol_map,
    read_tpm_matrix,
    to_gene_matrix,
    type_probability_matrix,
)
from backend.python.compute.tumor_intelligence.genomic_data import ensure_source

GDC_HUB = "https://gdc-hub.s3.us-east-1.amazonaws.com/download"
PCAWG_HUB = "https://pcawg-hub.s3.us-east-1.amazonaws.com/download"
LEDGER = TYPER_DIR / "test_run_ledger.jsonl"
REPORT_PATH = ROOT_DIR / "research" / "results" / "cancer_typing_v2_report.md"
METRICS_PATH = ROOT_DIR / "research" / "results" / "cancer_typing_v2_metrics.json"
BOOTSTRAPS = 2000
PCAWG_PROJECTS = {"LIRI-JP": "LIHC", "OV-AU": "OV", "PACA-AU": "PAAD", "RECA-EU": "KIRC", "ESAD-UK": "ESCA"}
GDC_PROJECTS = ("CMI-MBC", "CMI-MPC", "WCDT-MCRPC", "NCICCR-DLBCL", "CGCI-HTMCP-DLBCL", "CTSP-DLBCL1", "CDDP_EAGLE-1", "EXCEPTIONAL_RESPONDERS-ER")
METASTATIC_WORDS = ("metasta", "recurrent")
PRIMARY, METASTATIC, NORMAL = "primary", "metastatic", "normal"


def _breast_rule(site: str, diagnosis: str) -> Optional[str]:
    return "BRCA" if site == "Breast" and diagnosis != "Not Reported" else None


def _exceptional_rule(site: str, diagnosis: str) -> Optional[str]:
    text = diagnosis.lower()
    if site == "Colon" and "adenocarcinoma" in text:
        return "COAD"
    if site == "Bronchus and lung" and "adenocarcinoma" in text:
        return "LUAD"
    if "glioblastoma" in text:
        return "GBM"
    if site == "Breast" and ("duct" in text or "lobular" in text):
        return "BRCA"
    if site == "Esophagus" and "adenocarcinoma" in text:
        return "ESCA"
    return None


def _dlbcl_rule(site: str, diagnosis: str) -> Optional[str]:
    return "DLBC" if "diffuse large b-cell" in diagnosis.lower() else None


GDC_RULES = {
    "CMI-MBC": _breast_rule,
    "CMI-MPC": lambda site, diagnosis: "PRAD" if site == "Prostate gland" else None,
    "WCDT-MCRPC": lambda site, diagnosis: "PRAD",
    "NCICCR-DLBCL": _dlbcl_rule,
    "CGCI-HTMCP-DLBCL": _dlbcl_rule,
    "CTSP-DLBCL1": _dlbcl_rule,
    "CDDP_EAGLE-1": lambda site, diagnosis: "LUAD" if site == "Bronchus and lung" and ("adenocarcinoma" in diagnosis.lower() or "acinar" in diagnosis.lower() or "solid carcinoma" in diagnosis.lower()) else None,
    "EXCEPTIONAL_RESPONDERS-ER": _exceptional_rule,
}


def sample_kind(text: str, include_normals: bool = False) -> Optional[str]:
    lowered = str(text).lower()
    if include_normals and ("normal - solid tissue" in lowered or "normal - tissue adjacent" in lowered):
        return NORMAL
    if "normal" in lowered or "cell line" in lowered:
        return None
    return METASTATIC if any(word in lowered for word in METASTATIC_WORDS) else PRIMARY


def download(url: str, target: Path) -> Path:
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        request = urllib.request.Request(url, headers={"User-Agent": "PERSEPHONE-Research/1.0"})
        with urllib.request.urlopen(request, timeout=300) as response, open(partial, "wb") as handle:
            shutil.copyfileobj(response, handle, 1 << 20)
        partial.replace(target)
    return target


def load_gdc(project: str, genes: List[str], mapping: Dict[str, List[str]]) -> Tuple[pd.DataFrame, np.ndarray]:
    clinical = pd.read_csv(download(f"{GDC_HUB}/{project}.clinical.tsv.gz", TEST_DATA_DIR / f"{project}.clinical.tsv.gz"), sep="\t", low_memory=False)
    clinical = clinical.drop_duplicates("sample").set_index("sample")
    rule = GDC_RULES[project]
    table = pd.DataFrame(index=clinical.index)
    table["cancer"] = [rule(str(s), str(d)) for s, d in zip(clinical["primary_site"], clinical["primary_diagnosis.diagnoses"])]
    table["kind"] = [sample_kind(k) for k in clinical["sample_type.samples"]]
    table["cohort"] = project
    table["group"] = "GDC"
    table = table[table["cancer"].notna() & table["kind"].notna()]

    path = download(f"{GDC_HUB}/{project}.star_tpm.tsv.gz", TEST_DATA_DIR / f"{project}.star_tpm.tsv.gz")
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")[1:]
    rows = [i for i, name in enumerate(header) if name in table.index]
    wanted = {row for ids in mapping.values() for row in ids}
    names, frame = read_tpm_matrix(path, wanted, lambda _: rows)
    return table.loc[names], to_gene_matrix(frame, genes, mapping)


def load_pcawg(genes: List[str], mapping: Dict[str, List[str]], projects: Dict[str, str] = PCAWG_PROJECTS, include_normals: bool = False) -> Tuple[pd.DataFrame, np.ndarray]:
    kinds = pd.read_csv(download(f"{PCAWG_HUB}/sp_specimen_type", TEST_DATA_DIR / "sp_specimen_type"), sep="\t").set_index("icgc_specimen_id")["dcc_specimen_type"]
    codes = pd.read_csv(download(f"{PCAWG_HUB}/project_code_sp", TEST_DATA_DIR / "project_code_sp"), sep="\t").set_index("icgc_specimen_id")["dcc_project_code"]
    with open(PCAWG_EXPRESSION, encoding="utf-8") as handle:
        header = handle.readline().rstrip("\n").split("\t")[1:]
    usable = [s for s in header if codes.get(s) in projects and sample_kind(kinds.get(s, "normal"), include_normals) is not None]
    table = pd.DataFrame({
        "cancer": [projects[codes[s]] for s in usable],
        "kind": [sample_kind(kinds[s], include_normals) for s in usable],
        "cohort": [f"PCAWG {codes[s]}" for s in usable],
        "group": "PCAWG",
    }, index=usable)

    stripped = {gene: [row.split(".")[0] for row in rows] for gene, rows in mapping.items()}
    wanted = {row for rows in stripped.values() for row in rows}
    frames = []
    for chunk in pd.read_csv(PCAWG_EXPRESSION, sep="\t", usecols=["feature", *usable], index_col=0, chunksize=2000, dtype={s: np.float32 for s in usable}):
        chunk.index = chunk.index.astype(str).str.split(".").str[0]
        chosen = chunk[chunk.index.isin(wanted)]
        if len(chosen):
            frames.append(chosen)
    frame = pd.concat(frames)
    frame = frame[~frame.index.duplicated()][usable]
    return table, to_gene_matrix(frame, genes, stripped)


def macro_recall(top: np.ndarray, truth: np.ndarray) -> float:
    return float(np.mean([(top[truth == c] == c).mean() for c in np.unique(truth)]))


def paired_interval(new_top: np.ndarray, old_top: np.ndarray, truth: np.ndarray, seed: int) -> Tuple[float, float, float]:
    """New minus current, resampling samples within each cancer."""
    generator = np.random.default_rng(seed)
    by_cancer = [np.where(truth == c)[0] for c in np.unique(truth)]
    differences = []
    for _ in range(BOOTSTRAPS):
        chosen = np.concatenate([generator.choice(rows, len(rows)) for rows in by_cancer])
        differences.append(macro_recall(new_top[chosen], truth[chosen]) - macro_recall(old_top[chosen], truth[chosen]))
    return macro_recall(new_top, truth) - macro_recall(old_top, truth), float(np.percentile(differences, 2.5)), float(np.percentile(differences, 97.5))


def scores(subset: np.ndarray, new_top: np.ndarray, old_top: np.ndarray, truth: np.ndarray) -> Optional[Dict]:
    if not subset.any():
        return None
    return {
        "samples": int(subset.sum()),
        "cancers": int(len(np.unique(truth[subset]))),
        "new_mean_cancer_recall": macro_recall(new_top[subset], truth[subset]),
        "current_mean_cancer_recall": macro_recall(old_top[subset], truth[subset]),
        "new_pooled": float((new_top[subset] == truth[subset]).mean()),
        "current_pooled": float((old_top[subset] == truth[subset]).mean()),
    }


def pooled_without(per_cancer: Dict, excluded: str) -> Dict[str, float]:
    rows = [row for code, row in per_cancer.items() if code != excluded]
    total = sum(row["samples"] for row in rows)
    return {name: sum(row[name] * row["samples"] for row in rows) / total for name in ("new", "current")}


def _percent(value: Optional[float]) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def render(metrics: Dict) -> str:
    main = metrics["primary_tumors"]
    d = metrics["difference"]
    lines = [
        "# Cancer Typing v2: Untouched Test",
        "",
        f"- **Run (UTC):** `{metrics['run_utc']}`",
        f"- **Runs of this test so far:** {metrics['test_runs']}",
        f"- **Model:** `{metrics['model_config']}`, trained on {metrics['training_samples']}",
        "- **Design, fixed before testing:** `research/preregistration/cancer_typing_v2.md`",
        "",
        "> Research use only. These cohorts have known diagnoses, so this is not a test on cancers of unknown primary. No clinician reviewed these results.",
        "",
        "## Result",
        "",
        f"Primary tumors: {main['samples']} samples across {main['cancers']} cancers. The new model counts as better only if the interval excludes zero.",
        "",
        "| Measure | New model | Current router |",
        "| :--- | :--- | :--- |",
        f"| Mean per-cancer recall | {_percent(main['new_mean_cancer_recall'])} | {_percent(main['current_mean_cancer_recall'])} |",
        f"| Pooled accuracy | {_percent(main['new_pooled'])} | {_percent(main['current_pooled'])} |",
        "",
        f"Difference in mean per-cancer recall: **{d['estimate'] * 100:+.1f} points** (95% CI {d['low'] * 100:+.1f} to {d['high'] * 100:+.1f}). {'The new model is better by the fixed rule.' if d['low'] > 0 else 'This does not meet the fixed rule for better.' }",
        "",
        f"Without DLBC, which is {metrics['per_cancer'].get('DLBC', {}).get('samples', 0)} of these samples, pooled accuracy is {_percent(metrics['pooled_without_largest']['new'])} for the new model and {_percent(metrics['pooled_without_largest']['current'])} for the current router.",
        "",
        "## By pipeline and sample type",
        "",
        "PCAWG is FPKM-UQ, which the current router's conversion was not built for, so its PCAWG figures are not a fair baseline.",
        "",
        "| Group | Samples | Cancers | New, per-cancer | Current, per-cancer | New, pooled | Current, pooled |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for name, row in metrics["groups"].items():
        if row:
            lines.append(f"| {name} | {row['samples']} | {row['cancers']} | {_percent(row['new_mean_cancer_recall'])} | {_percent(row['current_mean_cancer_recall'])} | {_percent(row['new_pooled'])} | {_percent(row['current_pooled'])} |")
    u = metrics["uncertain"]
    lines += [
        "",
        "## Each cancer, primary tumors",
        "",
        "| Cancer | Samples | Cohorts | New | Current | New model most often said |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for code, row in metrics["per_cancer"].items():
        lines.append(f"| {code} | {row['samples']} | {', '.join(row['cohorts'])} | {_percent(row['new'])} | {_percent(row['current'])} | {row['confused']} |")
    lines += [
        "",
        "## The uncertain output",
        "",
        f"The threshold of {u['threshold']:.2f} was fixed before testing, aiming for {_percent(u['target'])} accuracy on answered tumors in the training cohorts, where it answered {_percent(u['selection_answered'])}.",
        "",
        f"On the untouched primary tumors, the model answered **{_percent(u['answered'])}**, with **{_percent(u['accuracy_when_answered'])}** accuracy on those. "
        + (f"Of tumors it said it was uncertain about, its top choice would have been right {_percent(u['accuracy_when_uncertain'])} of the time."
           if u["accuracy_when_uncertain"] is not None else "It never said it was uncertain, because the training cohorts already reached the target with every tumor answered, so this output did nothing in this test."),
        "",
        "## What this does not show",
        "",
        f"Only {main['cancers']} of 33 cancers have an untouched test here. These cohorts are not cancers of unknown primary, and they differ from the published CUP-AI-Dx test, so that comparison is context only.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the one test of the locked cancer typing model.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeat-look", action="store_true", help="Run again after an earlier test. The report will show it.")
    args = parser.parse_args()

    lock_path = TYPER_DIR / "lock.json"
    if not lock_path.exists():
        print("The model is not locked. Run scripts/train_cancer_typer.py first.")
        return 2
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if file_hash(PREREGISTRATION) != lock["preregistration_sha256"]:
        print("The design file changed after locking, so this would not be the test that was designed.")
        return 2
    if file_hash(TYPER_DIR / "typer.joblib") != lock["model_sha256"]:
        print("The model changed after locking.")
        return 2
    previous = len(LEDGER.read_text(encoding="utf-8").splitlines()) if LEDGER.exists() else 0
    if previous and not args.repeat_look:
        print(f"This test has already run {previous} time(s). A second look needs --repeat-look, and it will be recorded.")
        return 2

    artifact = joblib.load(TYPER_DIR / "typer.joblib")
    bridge = joblib.load(bridge_path(SPECIALIST_DIR))
    router = joblib.load(router_path(SPECIALIST_DIR))
    classes = list(router["classes"])
    assert classes == list(artifact["classes"])

    probe = pd.read_csv(ensure_source("gdc_probemap"), sep="\t")
    mapping = gene_symbol_map(probe, bridge.genes, atlas_synonyms())

    tables, matrices = [], []
    for project in GDC_PROJECTS:
        print(f"Loading {project}", flush=True)
        table, values = load_gdc(project, bridge.genes, mapping)
        tables.append(table)
        matrices.append(values)
    print("Loading PCAWG", flush=True)
    table, values = load_pcawg(bridge.genes, mapping)
    tables.append(table)
    matrices.append(values)
    table = pd.concat(tables)
    raw = np.vstack(matrices)
    del matrices

    position = {gene: i for i, gene in enumerate(bridge.genes)}
    new_probabilities = typer_probabilities(artifact, raw[:, [position[g] for g in artifact["genes"]]])
    old_probabilities = type_probability_matrix(router, aligned(bridge, raw, router["genes"], router["genome"].mean))

    truth = np.array([classes.index(c) for c in table["cancer"]])
    new_top, old_top = new_probabilities.argmax(axis=1), old_probabilities.argmax(axis=1)
    kind, group = table["kind"].values, table["group"].values
    primary = kind == PRIMARY

    estimate, low, high = paired_interval(new_top[primary], old_top[primary], truth[primary], args.seed)
    threshold = artifact["threshold"]["threshold"]
    confidence = new_probabilities.max(axis=1)
    answered = primary & (confidence >= threshold)
    uncertain = primary & ~answered

    per_cancer = {}
    for code in sorted(table["cancer"][primary].unique()):
        rows = primary & (table["cancer"].values == code)
        wrong = pd.Series(np.array(classes)[new_top[rows]])
        wrong = wrong[wrong != code].value_counts().head(3)
        per_cancer[code] = {
            "samples": int(rows.sum()),
            "cohorts": sorted(table["cohort"][rows].unique()),
            "new": float((new_top[rows] == truth[rows]).mean()),
            "current": float((old_top[rows] == truth[rows]).mean()),
            "confused": ", ".join(f"{k} ({v})" for k, v in wrong.items()) or "-",
        }

    TYPER_DIR.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps({"utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "model_sha256": lock["model_sha256"]}) + "\n")

    metrics = {
        "run_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "test_runs": previous + 1,
        "model_config": artifact["config"],
        "training_samples": artifact["training_samples"],
        "selection_scores": artifact["selection_scores"],
        "primary_tumors": scores(primary, new_top, old_top, truth),
        "difference": {"estimate": estimate, "low": low, "high": high},
        "groups": {
            "GDC STAR, primary": scores(primary & (group == "GDC"), new_top, old_top, truth),
            "PCAWG, primary": scores(primary & (group == "PCAWG"), new_top, old_top, truth),
            "Metastatic or recurrent": scores(~primary, new_top, old_top, truth),
        },
        "per_cancer": per_cancer,
        "uncertain": {
            "threshold": threshold,
            "target": 0.90,
            "selection_answered": artifact["threshold"]["answered"],
            "reached_target_in_selection": artifact["threshold"]["reached_target"],
            "answered": float(answered.sum() / primary.sum()),
            "accuracy_when_answered": float((new_top[answered] == truth[answered]).mean()) if answered.any() else None,
            "accuracy_when_uncertain": float((new_top[uncertain] == truth[uncertain]).mean()) if uncertain.any() else None,
        },
    }
    metrics["pooled_without_largest"] = pooled_without(per_cancer, "DLBC")
    METRICS_PATH.write_text(json.dumps(metrics, indent=1), encoding="utf-8")
    REPORT_PATH.write_text(render(metrics), encoding="utf-8", newline="\n")
    print(f"Wrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
