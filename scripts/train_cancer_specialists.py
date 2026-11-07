#!/usr/bin/env python3
"""
scripts/train_cancer_specialists.py

Trains one specialist per TCGA cancer type, tests each one on other cancers' samples, checks the gene
tables against established biology and writes the research report.

Every number in the report comes from this run.
"""

import os

for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "2")

import argparse
import datetime
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS
from backend.python.compute.tumor_intelligence.cancer_models import benjamini_hochberg
from backend.python.compute.tumor_intelligence.cancer_router import router_path, train_router
from backend.python.compute.tumor_intelligence.cancer_trainer import gene_table_path, summary_path, train_cancer
from backend.python.compute.tumor_intelligence.genomic_data import DATA_DIR, GENOMICS_FOLDER, SOURCES

REPORT_PATH = ROOT_DIR / "research" / "results" / "cancer_specialists_report.md"
METRICS_PATH = ROOT_DIR / "research" / "results" / "cancer_specialists_metrics.json"
GTEX_BENCHMARK_PATH = ROOT_DIR / "research" / "results" / "gtex_benchmark_metrics.json"

# Well established cancer gene and cancer type pairs, used only as a sanity check on the gene tables.
POSITIVE_CONTROLS = [
    ("BRCA", "TP53"), ("BRCA", "PIK3CA"), ("BRCA", "ERBB2"), ("LUAD", "KRAS"), ("LUAD", "EGFR"), ("LUAD", "STK11"),
    ("LUSC", "TP53"), ("SKCM", "BRAF"), ("SKCM", "NRAS"), ("COAD", "APC"), ("COAD", "KRAS"), ("READ", "APC"),
    ("PAAD", "KRAS"), ("KIRC", "VHL"), ("KIRC", "PBRM1"), ("GBM", "EGFR"), ("GBM", "PTEN"), ("LGG", "IDH1"),
    ("LGG", "ATRX"), ("THCA", "BRAF"), ("UVM", "GNAQ"), ("UVM", "GNA11"), ("LAML", "FLT3"), ("LAML", "NPM1"),
    ("PRAD", "SPOP"), ("OV", "TP53"), ("HNSC", "TP53"), ("BLCA", "FGFR3"), ("UCEC", "PTEN"), ("TGCT", "KIT"),
    ("LIHC", "CTNNB1"), ("STAD", "CDH1"), ("MESO", "BAP1"), ("ACC", "CTNNB1"), ("KIRP", "MET"), ("CESC", "PIK3CA"),
]
# Very long genes that are commonly mutated by chance and are not established drivers.
NEGATIVE_CONTROLS = ["TTN", "MUC16", "OBSCN", "SYNE1", "RYR2", "CSMD3", "LRP1B", "USH2A"]


def _train_one(args):
    code, seed = args
    try:
        train_cancer(code, seed=seed)
        return code, None
    except Exception as err:
        return code, f"{type(err).__name__}: {err}"


def known_biology_check(codes):
    tables = {c: pd.read_csv(gene_table_path(c), index_col=0, low_memory=False) for c in codes}
    positives = []
    for code, gene in POSITIVE_CONTROLS:
        if code in tables:
            positives.append({"cancer": code, "gene": gene,
                              "flagged": bool(gene in tables[code].index and tables[code].loc[gene, "known_driver_candidate"])})
    flags = sum(int(tables[c].reindex(NEGATIVE_CONTROLS)["known_driver_candidate"].fillna(False).astype(bool).sum())
                + int(tables[c].reindex(NEGATIVE_CONTROLS)["novel_selected_candidate"].fillna(False).astype(bool).sum())
                for c in tables)
    # Frequency alone is the naive alternative: how often is a long passenger gene above the same cut-off?
    naive = sum(int((tables[c].reindex(NEGATIVE_CONTROLS)["mutation_frequency"] >= 0.03).sum()) for c in tables)
    return {"positives": positives, "negative_flags": flags, "negative_naive_flags": naive,
            "negative_possible": len(NEGATIVE_CONTROLS) * len(tables)}


def _fmt(value, digits=3):
    return "-" if value is None or (isinstance(value, float) and np.isnan(value)) else f"{value:.{digits}f}"


def gtex_lines():
    if not GTEX_BENCHMARK_PATH.is_file():
        return []
    benchmark = json.loads(GTEX_BENCHMARK_PATH.read_text(encoding="utf-8"))
    tested = [r for r in benchmark["rows"] if r["status"] == "tested"]
    lines = ["### Could GTEx Healthy Tissue Fill the Gaps?", "",
             "To test this, cancers that have real TCGA normals were trained using GTEx normals only, then scored on the real normals they never saw. "
             f"The rule, fixed before the run, required a median of at least {benchmark['min_median_normals_called_normal'] * 100:.0f}% of real normals called normal and {benchmark['min_median_tumors_called_tumor'] * 100:.0f}% of tumors called tumor.", "",
             f"**Result: {'passed' if benchmark['passes'] else 'failed'}.** Median real normals called normal: {benchmark['median_real_normals_called_normal'] * 100:.1f}%. Median tumors called tumor: {benchmark['median_tumors_called_tumor'] * 100:.1f}%. "
             + ("GTEx models were used." if benchmark["passes"] else "No GTEx model is used, so cancers without enough TCGA normals remain refused."), "",
             "| Cancer | GTEx normals | AUROC against GTEx | Tumors called tumor | Real normals | Real normals called normal | Real normals called tumor |",
             "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
    for r in tested:
        lines.append(f"| {r['cancer']} | {r['n_gtex_normals']} | {r['auroc_against_gtex']:.4f} | {r['tumors_called_tumor'] * 100:.1f}% | {r['n_real_normals']} | {r['real_normals_called_normal'] * 100:.1f}% | {r['real_normals_called_tumor'] * 100:.1f}% |")
    lines += ["", "Near-perfect AUROC against GTEx alongside these failures suggests the models mostly separate the two studies. Normal tissue next to a tumor may also truly differ from healthy tissue. This benchmark cannot separate those causes, and either one rules out these models. It tested this one approach, a per-gene conversion on a single sample, and does not show that no correction could work.", ""]
    return lines


def write_report(summaries, failures, router, biology, gain_fdr, args):
    tissue = {c: s["tumor_vs_normal"] for c, s in summaries.items()}
    outcome = {c: s["outcome"] for c, s in summaries.items()}
    tissue_ok = [c for c in tissue if tissue[c]["status"] == "trained"]
    outcome_ok = [c for c in outcome if outcome[c]["status"] == "trained"]
    significant = [c for c in outcome_ok if gain_fdr.get(c, 1.0) < 0.05]
    used = [c for c in outcome_ok if outcome[c]["adds_to_clinical"]]
    site_tissue = [c for c in tissue_ok if tissue[c]["validation_scheme"] == "held_out_sites"]
    positive_hits = sum(p["flagged"] for p in biology["positives"])
    oncokb = DATA_DIR / GENOMICS_FOLDER / "oncokb_cancer_genes.tsv"

    lines = [
        "# PERSEPHONE Per-Cancer Specialists: Validation Report",
        "",
        f"- **Generated (UTC):** `{datetime.datetime.now(datetime.timezone.utc).isoformat()}`",
        f"- **Git commit:** `{next(iter(summaries.values()))['git_commit']}` (working tree may contain uncommitted changes)",
        f"- **Command:** `python scripts/train_cancer_specialists.py --seed {args.seed}`",
        f"- **Data files:** {len(SOURCES)} pinned by SHA-256 in `genomic_manifest.json`. OncoKB list SHA-256 `{hashlib.sha256(oncokb.read_bytes()).hexdigest()}` (live list, recorded here rather than pinned).",
        "",
        "> Research use only. These models are not diagnostic devices or treatment recommendations. Gene lists are hypotheses, not target recommendations.",
        "",
        "## 1. Summary",
        "",
        f"- Specialists built: **{len(summaries)} of {len(CANCERS)}** cancer types.",
        f"- Tumor vs normal models: **{len(tissue_ok)}**. The other {len(summaries) - len(tissue_ok)} types have too few normal samples and were refused.",
        f"- Outcome models trained: **{len(outcome_ok)}**. The other {len(summaries) - len(outcome_ok)} types have too few events and were refused.",
        f"- Outcome models that beat clinical variables after correcting for testing all cancers (FDR < 0.05): **{len(significant)}**"
        f"{' (' + ', '.join(sorted(significant)) + ')' if significant else ''}.",
        f"- Outcome models actually used, by the per-cancer rule: **{len(used)}** ({', '.join(sorted(used)) or 'none'}). "
        f"Any used model missing from the corrected list above is weaker evidence.",
        f"- Established cancer genes recovered: **{positive_hits} of {len(biology['positives'])}**. Long passenger genes flagged: "
        f"**{biology['negative_flags']} of {biology['negative_possible']}** possible, compared with {biology['negative_naive_flags']} using mutation frequency alone.",
        "",
        "## 2. Tumor vs Normal Tissue",
        "",
        "Validation holds out whole tissue source sites where possible. Thresholds are set inside each training fold. "
        "\"Normal\" is tissue next to a tumor in a cancer patient, not tissue from a healthy person, except where the Normals column says GTEx. "
        "GTEx models use healthy donors from a different study, held out by donor, and part of their AUROC may reflect that difference. Their real test is in `gtex_benchmark_metrics.json` and the external report.",
        "",
        "| Cancer | Normals | Tumor / normal | Validation | AUROC (95% CI) | Atlas panel | Best single gene | Decided | Missed tumors | False tumor calls | Stage I AUROC (N) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for code in sorted(tissue_ok):
        t, m = tissue[code], tissue[code]["metrics"]
        scheme = "sites" if t["validation_scheme"] == "held_out_sites" else "patients"
        lines.append(f"| {code} | {t.get('normal_source', 'TCGA')} | {m['n_tumor']} / {m['n_normal']} | {scheme} | {m['auroc']:.4f} ({m['auroc_ci95'][0]:.3f}-{m['auroc_ci95'][1]:.3f}) | "
                     f"{m['atlas_panel_auroc']:.4f} | {m['single_gene_auroc']:.4f} ({t['single_gene']}) | {m['decided_fraction'] * 100:.1f}% | "
                     f"{m['missed_tumors']} | {m['false_tumor_calls']} | {_fmt(m['stage1_auroc'])} ({m['stage1_n']}) |")
    lines += ["", f"Validated on held-out sites: {len(site_tissue)} of {len(tissue_ok)}.", "",
              "**Refused:** " + "; ".join(f"{c} ({tissue[c]['reason'].split(';')[0]})" for c in sorted(tissue) if c not in tissue_ok), "",
              *gtex_lines(),
              "## 3. Outcome Risk Compared With Clinical Variables", "",
              "Harrell's C on held-out data (0.5 is chance). The specialist picks its features inside each training fold. "
              "It is used only when the 95% CI of its gain over clinical variables excludes zero; otherwise that cancer uses the clinical model.",
              "",
              "| Cancer | Endpoint | Patients / events | Clinical inputs | Clinical C | Atlas panel C | Transcriptome C | With mutations C | Specialist C | Gain (95% CI) | FDR | Validation | Used |",
              "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
    for code in sorted(outcome_ok):
        o, m = outcome[code], outcome[code]["metrics"]
        by = m["concordance_by_features"]
        scheme = "sites" if o["validation_scheme"] == "held_out_sites" else "patients"
        lines.append(f"| {code} | {o['endpoint']} | {m['n_patients']} / {m['n_events']} | {', '.join(m['clinical_variables'])} | {_fmt(by['clinical'])} | "
                     f"{_fmt(by['atlas_panel'])} | {_fmt(by['transcriptome'])} | {_fmt(by['transcriptome_mutations'])} | {_fmt(m['concordance_specialist'])} | "
                     f"{m['gain_over_clinical']:+.3f} ({m['gain_ci95'][0]:+.3f}, {m['gain_ci95'][1]:+.3f}) | {_fmt(gain_fdr.get(code))} | {scheme} | {o['feature_set_used']} |")
    refused = [c for c in outcome if c not in outcome_ok]
    lines += ["", "**Refused:** " + ("; ".join(f"{c} ({outcome[c]['n_events']} events)" for c in sorted(refused)) or "none"), "",
              "## 4. Genome-Wide Gene Tables", "",
              "Each cancer has a table of every gene with mutation, copy number, tumor vs normal expression, outcome association and Atlas annotation. "
              "A mutation counts as evidence only if the gene has more protein-changing mutations than its silent mutations predict. "
              "A copy change counts only for a gene with a matching OncoKB role whose expression tracks its copy number.", "",
              "| Cancer | Genes | Mutation samples | Known driver candidates | Top candidates | Other selected genes | Surface candidates | Top surface candidates (fewest vital tissues first) |",
              "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
    for code in sorted(summaries):
        t = summaries[code]["targets"]
        c = t["counts"]
        lines.append(f"| {code} | {c['genes_profiled']} | {summaries[code]['n_mutation_samples']} | {c['known_driver_candidates']} | {', '.join(r['gene'] for r in t['known_drivers'][:6]) or '-'} | "
                     f"{c['novel_selected_candidates']} | {c['surface_target_candidates']} | {', '.join(r['gene'] for r in t['surface_targets'][:5]) or '-'} |")
    missed = [f"{p['gene']} in {p['cancer']}" for p in biology["positives"] if not p["flagged"]]
    lines += ["", f"Established pairs not flagged: {', '.join(missed) or 'none'}.", "",
              "**Rules added after a first look:** the first run missed FGFR3 and KIT among others, so a recurrent-residue rule was added, and it found LAML had no mutation data, so a LAML source was added. "
              "The established-gene count above is therefore not an untouched test. The long passenger genes remained a check on that change.", "",
              "## 5. Giving a Specialist the Wrong Cancer", "",
              f"A cancer type model across all {len(router['per_cancer'])} types checks each sample. A specialist refuses when its own type gets under "
              f"{router['gate_min_probability'] * 100:.0f}% probability. This gate was added because the first version, which only checked similarity to training tissue, "
              "refused as few as 2% of other cancers for some specialists. Results are on held-out data.", "",
              f"- Top-choice accuracy: **{router['accuracy'] * 100:.1f}%** on {router['n_samples']} samples (balanced across cancers: {router['balanced_accuracy'] * 100:.1f}%).", "",
              "| Specialist | Validation | Samples | Correct top choice | Own samples refused | Other cancers accepted | Most accepted other cancers |",
              "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]
    for code, m in sorted(router["per_cancer"].items()):
        scheme = "sites" if m["validation_scheme"] == "held_out_sites" else "patients"
        lines.append(f"| {code} | {scheme} | {m['n_samples']} | {m['recall'] * 100:.1f}% | {m['own_samples_refused'] * 100:.1f}% | {m['other_cancers_accepted'] * 100:.1f}% | "
                     + ", ".join(f"{o['cancer']}: {o['rate'] * 100:.0f}%" for o in m["most_accepted_other_cancers"]) + " |")
    lines += ["", "## 6. Limitations", "",
              "1. **This report is TCGA only.** Held-out sites are stricter than held-out patients, but TCGA RNA-seq came mostly from one centre and one pipeline. Results on other labs' data are in `external_validation_report.md` and are much weaker, and the first run, in `external_validation_locked_v1_report.md`, is the untouched test.",
              "1b. **Gene set changed after seeing external results.** Models use only genes that agree across RNA-seq pipelines. Agreement was measured on TCGA samples alone, but the change was prompted by the first external run.",
              "2. **Tumor vs normal is an easy task and does not show screening ability.** A single gene often comes close. Samples come from resected tumors and neighbouring tissue, so nothing here shows detection of early disease in people not yet diagnosed, or in blood.",
              "3. **Batch effects are not ruled out.** The public files lack the plate identifiers needed to check whether tumors and normals were processed separately. The cancer type check could also learn differences between per-cancer data files.",
              "4. **Input must match TCGA.** Models expect log2(normalized RSEM + 1). Other pipelines need harmonizing first and may be refused or scored unreliably.",
              "5. **Clinical baselines are basic.** They include age, stage, grade and, for prostate, Gleason score where recorded. They omit molecular subtype, such as breast receptor status or glioma IDH status, and treatment. Gains in BRCA and LGG in particular may mostly rediscover those known subtypes.",
              "6. **Copy-number and mutation tables cover cohort frequency only.** Driver and target flags are screening hypotheses from one data source; they are not functional evidence. The public MC3 file covers only part of each cohort and has no LAML calls, so LAML uses the original WUSTL calls, which came from a different pipeline.",
              "7. **Surface candidates are not safety-cleared.** Atlas normal tissue staining covers a limited set of vital tissues and depends on antibody quality.",
              "8. **The Atlas (TCGA) prognostic columns are excluded from all model inputs.** They come from the same patients and would leak. They appear in gene tables as description only.",
              "9. **No per-cancer longitudinal model.** The PSA simulator stays prostate-only because no comparable public tumor marker time series was added for the other cancers.",
              ""]
    if failures:
        lines += ["## 7. Training Failures", ""] + [f"- {code}: {error}" for code, error in failures.items()] + [""]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Train and validate one specialist per cancer type.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("--report-only", action="store_true", help="Reuse trained specialists")
    args = parser.parse_args()

    failures = {}
    if not args.report_only:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for code, error in pool.map(_train_one, [(c, args.seed) for c in CANCERS]):
                print(f"{code}: {'failed: ' + error if error else 'trained'}", flush=True)
                if error:
                    failures[code] = error

    summaries = {c: json.loads(summary_path(c).read_text(encoding="utf-8")) for c in CANCERS if summary_path(c).is_file()}
    codes = sorted(summaries)
    tested = [c for c in codes if summaries[c]["outcome"]["status"] == "trained"]
    adjusted = benjamini_hochberg(np.array([summaries[c]["outcome"]["metrics"]["p_no_gain"] for c in tested]))
    gain_fdr = {c: float(v) for c, v in zip(tested, adjusted)}
    if not args.report_only:
        print("Training the cancer type check", flush=True)
        train_router(seed=args.seed, progress=lambda message: print(message, flush=True))
    router = joblib.load(router_path())["metrics"]
    biology = known_biology_check(codes)
    write_report(summaries, failures, router, biology, gain_fdr, args)
    METRICS_PATH.write_text(json.dumps({"specialists": summaries, "gain_fdr": gain_fdr, "cancer_type_check": router,
                                        "known_biology": biology, "failures": failures}, indent=1), encoding="utf-8")
    print(f"Report written to {REPORT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
