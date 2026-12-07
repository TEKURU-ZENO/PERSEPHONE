#!/usr/bin/env python3
"""
PERSEPHONE Cellular Response Intelligence Benchmark (`Workstreams A-D`)
on real measured `tahoebio/Tahoe-100M` single-cell pseudobulk differential expression.

Modes:
  python -u scripts/run_cellular_response_benchmark.py --eval-splits-only
      Runs Splits 1-4 across all cached Tahoe-100M shards without invoking CellGemma GPU.
  python -u scripts/run_cellular_response_benchmark.py --generate
      Loads official google/cellgemma-e4b once on GPU, generates & caches all 16 held-out A549
      predictions to cellgemma_tahoe_predictions.jsonl, then scores Splits 1-4 + GPU Head-to-Head.
  python -u scripts/run_cellular_response_benchmark.py
      Scores Splits 1-4 + GPU Head-to-Head from cached cellgemma_tahoe_predictions.jsonl.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

CG_DEPS_PATH = Path(r"C:\Users\Dev Mehta\.gemini\antigravity\brain\6a1d99a5-7691-4033-a869-6f056ffe847e\scratch\cg_deps")
if "--generate" in sys.argv and CG_DEPS_PATH.exists() and str(CG_DEPS_PATH) not in sys.path:
    sys.path.insert(0, str(CG_DEPS_PATH))

import numpy as np
import pandas as pd
from scipy.stats import wasserstein_distance
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.python.compute.cell_response import cellgemma as CG
from backend.python.compute.mosaic.cellular_router import AdaptiveCellularResponseRouter
from backend.python.compute.mosaic.perturbation_comparator import Zo1SingleCellOperator

OUT_DIR = ROOT / "research" / "evidence_extensions" / "cellular_benchmark"
CG_CACHE_PATH = OUT_DIR / "cellgemma_tahoe_predictions.jsonl"
PREREG_PATH = ROOT / "research" / "preregistration" / "cellular_response_programme.md"
DRUG_META_PATH = ROOT / "data" / "tahoe" / "drug_metadata.parquet"

CG_DEPS_PATH = Path(r"C:\Users\Dev Mehta\.gemini\antigravity\brain\6a1d99a5-7691-4033-a869-6f056ffe847e\scratch\cg_deps")
A549_SHARDS = (0, 1, 2, 3, 4, 5)
CROSS_CELL_SHARDS = (25, 50, 75)


def locate_cached_snapshots() -> Tuple[Path, Path]:
    hub = Path.home() / ".cache" / "huggingface" / "hub"
    cg_snaps = sorted((hub / "models--google--cellgemma-e4b" / "snapshots").glob("*"))
    th_snaps = sorted((hub / "datasets--tahoebio--Tahoe-100M" / "snapshots").glob("*"))
    if not cg_snaps or not th_snaps:
        raise FileNotFoundError("Cached google/cellgemma-e4b or tahoebio/Tahoe-100M snapshots missing in ~/.cache/huggingface/hub.")
    return cg_snaps[0], th_snaps[0]


def hash_u01(salt: str, key: str) -> float:
    h = hashlib.sha256(f"{salt}:{key}".encode("utf-8")).hexdigest()[:8]
    return int(h, 16) / float(16**8)


def pseudobulk_control_a549(cg_snap: Path, tahoe_genes: Sequence[str]) -> Tuple[np.ndarray, Any, Dict[str, float]]:
    controls = json.loads((cg_snap / "controls_sample.json").read_text(encoding="utf-8"))
    block = controls["tahoe"]
    summed = np.expm1(np.array([c["expression"] for c in block["cells"]], dtype=np.float64)).sum(axis=0)
    control = CG.normalise_counts({g.upper(): float(v) for g, v in zip(block["genes"], summed)}, tahoe_genes, CG.TARGET_SUM["tahoe"])
    decoder, mean_delta = CG.load_decoder(cg_snap / "decoders" / "tahoe")
    return control, decoder, mean_delta


def load_tahoe_conditions(
    tahoe_snap: Path,
    tahoe_genes: Sequence[str],
    shard_ids: Sequence[int],
    drug_meta: pd.DataFrame,
    min_gene_coverage: float = 0.85,
    allowed_genes: Optional[List[str]] = None,
) -> Tuple[pd.DataFrame, List[str], np.ndarray]:
    """
    Loads Tahoe-100M pseudobulk differential expression shards into aligned:
      - meta_df: [cell_line, drug, conc_um, moa_broad, moa_fine, targets, smiles, n_cells_trt]
      - genes_kept: list of G aligned gene symbols
      - Y_lfc: float32 [N, G] log2FoldChange matrix (NaN preserved for truly unmeasured entries)
    """
    p_dir = tahoe_snap / "metadata" / "pseudobulk_differential_expression"
    gene_set = set(tahoe_genes)
    parts = []
    for sid in shard_ids:
        fp = p_dir / f"train-{sid:05d}-of-01026.parquet"
        d = pd.read_parquet(fp, columns=["Cell_Name_Vevo", "drug", "concentration", "gene_name", "log2FoldChange", "n_cells_trt"])
        d["gu"] = d["gene_name"].astype(str).str.upper()
        d = d[d["gu"].isin(gene_set)]
        parts.append(d)
    raw = pd.concat(parts, ignore_index=True)

    # Aggregate plate replicates safely & pivot onto (cell_line, drug, conc)
    raw["conc_r"] = raw["concentration"].astype(float).round(4)
    cell_counts = raw.groupby(["Cell_Name_Vevo", "drug", "conc_r"])["n_cells_trt"].max()
    piv = raw.pivot_table(index=["Cell_Name_Vevo", "drug", "conc_r"], columns="gu", values="log2FoldChange", aggfunc="mean")

    # Filter to drugs present in drug_metadata with valid SMILES
    dm = drug_meta.dropna(subset=["canonical_smiles"]).set_index("drug")
    keep_idx = [idx for idx in piv.index if str(idx[1]) in dm.index]
    piv = piv.loc[keep_idx]

    if allowed_genes is None:
        cov = piv.notna().mean(axis=0)
        genes_kept = [g for g in tahoe_genes if g in piv.columns and float(cov.get(g, 0.0)) >= min_gene_coverage]
    else:
        genes_kept = list(allowed_genes)
    piv = piv.reindex(columns=genes_kept)
    Y_lfc = piv.to_numpy(dtype=np.float32)

    meta_rows = []
    for cell_line, drug, conc_r in piv.index:
        d_str = str(drug)
        row_m = dm.loc[d_str]
        if isinstance(row_m, pd.DataFrame):
            row_m = row_m.iloc[0]
        meta_rows.append({
            "cell_line": str(cell_line),
            "drug": d_str,
            "conc_um": float(conc_r),
            "moa_broad": str(row_m.get("moa-broad") or "unclear"),
            "moa_fine": str(row_m.get("moa-fine") or "unclear"),
            "targets": str(row_m.get("targets") or ""),
            "smiles": str(row_m.get("canonical_smiles") or ""),
            "n_cells_trt": int(cell_counts.get((cell_line, drug, conc_r), 0)),
        })
    return pd.DataFrame(meta_rows), genes_kept, Y_lfc


def encode_drug_features(
    meta_df: pd.DataFrame,
    moa_vocab: Optional[List[str]] = None,
    target_vocab: Optional[List[str]] = None,
    include_moa: bool = True,
) -> Tuple[np.ndarray, List[str], List[str]]:
    """
    Deterministic multi-scale SMILES hashed k-mer fingerprint (256d) + scalar physicochemical
    counts (8d) + log10(dose_uM) + optionally known target & MoA mechanism one-hot vectors.
    """
    if moa_vocab is None:
        moa_vocab = sorted(m for m in meta_df["moa_fine"].unique() if m and m != "unclear")[:48]
    if target_vocab is None:
        tgts = set()
        for t_str in meta_df["targets"]:
            for t in str(t_str).split(","):
                ts = t.strip().upper()
                if ts and ts != "NONE":
                    tgts.add(ts)
        target_vocab = sorted(tgts)[:96]

    moa_map = {m: i for i, m in enumerate(moa_vocab)}
    tgt_map = {t: i for i, t in enumerate(target_vocab)}

    dim_fp = 256
    dim_phy = 8
    dim_moa = len(moa_vocab) if include_moa else 0
    dim_tgt = len(target_vocab) if include_moa else 0
    total_d = dim_fp + dim_phy + 1 + dim_moa + dim_tgt
    X = np.zeros((len(meta_df), total_d), dtype=np.float64)

    for r_idx, row in meta_df.iterrows():
        sm = str(row["smiles"] or "")
        # Hashed SMILES 3-to-6-mer chemical fingerprint
        fp = np.zeros(dim_fp, dtype=np.float64)
        for k in (3, 4, 5, 6):
            for i in range(max(0, len(sm) - k + 1)):
                sub = sm[i : i + k]
                hv = int(hashlib.md5(sub.encode("utf-8")).hexdigest()[:8], 16)
                fp[hv % dim_fp] += 1.0
        n_fp = np.linalg.norm(fp)
        if n_fp > 0:
            fp /= n_fp
        X[r_idx, :dim_fp] = fp

        # Scalar SMILES chemistry counts
        off = dim_fp
        X[r_idx, off + 0] = len(sm) / 100.0
        X[r_idx, off + 1] = sum(c.islower() for c in sm) / 30.0
        X[r_idx, off + 2] = sm.count("N") / 10.0
        X[r_idx, off + 3] = sm.count("O") / 10.0
        X[r_idx, off + 4] = (sm.count("F") + sm.count("Cl") + sm.count("Br")) / 5.0
        X[r_idx, off + 5] = sm.count("=") / 10.0
        X[r_idx, off + 6] = sm.count("(") / 15.0
        X[r_idx, off + 7] = sm.count("1") / 4.0

        # Dose coordinate
        X[r_idx, off + dim_phy] = math.log10(max(1e-3, float(row["conc_um"]))) / 2.0

        if include_moa:
            m_off = off + dim_phy + 1
            mf = str(row["moa_fine"] or "")
            if mf in moa_map:
                X[r_idx, m_off + moa_map[mf]] = 1.0
            t_off = m_off + dim_moa
            for t in str(row["targets"] or "").split(","):
                ts = t.strip().upper()
                if ts in tgt_map:
                    X[r_idx, t_off + tgt_map[ts]] = 1.0

    return X, moa_vocab, target_vocab


def evaluate_predictions(
    preds: np.ndarray,
    y_true_nan: np.ndarray,
    train_mean: np.ndarray,
    reliability: Optional[np.ndarray] = None,
) -> Tuple[Dict[str, float], np.ndarray, np.ndarray]:
    """
    Scores predictions across identically valid finite measured genes per perturbation:
      - Pearson Delta
      - Systema Pearson Delta (control/mean-shift subtracted)
      - DE-Gene Recall@50
      - Sign Accuracy over Top-200 True |DE| genes
      - 1D Wasserstein distance
      - Risk-Coverage Pearson Delta @ 50% top-confidence conditions
    """
    n = len(preds)
    pearsons = np.zeros(n, dtype=np.float64)
    systemas = np.zeros(n, dtype=np.float64)
    recalls = np.zeros(n, dtype=np.float64)
    signs = np.zeros(n, dtype=np.float64)
    wass = np.zeros(n, dtype=np.float64)

    for i in range(n):
        valid = np.isfinite(y_true_nan[i])
        y = y_true_nan[i, valid].astype(np.float64)
        p = preds[i, valid].astype(np.float64)
        tm = train_mean[valid].astype(np.float64)

        sp_std = float(np.std(p))
        sy_std = float(np.std(y))
        pearsons[i] = float(np.corrcoef(p, y)[0, 1]) if (sp_std > 1e-9 and sy_std > 1e-9) else 0.0

        ps = p - tm
        ys = y - tm
        sps = float(np.std(ps))
        sys_ = float(np.std(ys))
        systemas[i] = float(np.corrcoef(ps, ys)[0, 1]) if (sps > 1e-9 and sys_ > 1e-9) else 0.0

        top50_true = set(np.argsort(-np.abs(y))[:50].tolist())
        top50_pred = set(np.argsort(-np.abs(p))[:50].tolist())
        recalls[i] = len(top50_true & top50_pred) / 50.0 if sp_std > 1e-9 else 0.0

        top200 = np.argsort(-np.abs(y))[:200]
        if sp_std > 1e-9:
            signs[i] = float(np.mean(np.sign(p[top200]) == np.sign(y[top200])))
        else:
            signs[i] = 0.5

        wass[i] = float(wasserstein_distance(p, y))

    if reliability is not None and n >= 4:
        k50 = max(1, n // 2)
        top_rel = np.argsort(-np.asarray(reliability, dtype=np.float64))[:k50]
        rc50 = float(np.mean(pearsons[top_rel]))
    else:
        rc50 = float(np.mean(pearsons))

    summary = {
        "pearson_delta_mean": round(float(np.mean(pearsons)), 4),
        "systema_pearson_mean": round(float(np.mean(systemas)), 4),
        "de_recall_at_50": round(float(np.mean(recalls)), 4),
        "sign_acc_top200": round(float(np.mean(signs)), 4),
        "wasserstein_1d": round(float(np.mean(wass)), 4),
        "risk_cov_pearson_50pct": round(rc50, 4),
    }
    return summary, pearsons, systemas


def paired_bootstrap_delta(a: np.ndarray, b: np.ndarray, reps: int = 1000, seed: int = 42) -> Dict[str, Any]:
    rng = np.random.default_rng(seed)
    n = len(a)
    diffs = np.empty(reps, dtype=np.float64)
    for r in range(reps):
        idx = rng.integers(0, n, size=n)
        diffs[r] = float(np.mean(a[idx] - b[idx]))
    return {
        "mean_diff": round(float(np.mean(a - b)), 4),
        "ci95": [round(float(np.percentile(diffs, 2.5)), 4), round(float(np.percentile(diffs, 97.5)), 4)],
        "bootstrap_reps": reps,
    }


def select_cellgemma_head_to_head_cohort(meta_df: pd.DataFrame) -> pd.DataFrame:
    """
    Preregistered deterministic selection:
      - 12 distinct moa-fine classes at A549 0.50 uM (excluding 'unclear'), picking 1 drug per MoA
        by lowest sha256("persephone-tahoe-cg-v1:" + drug)
      - Plus 4 paired 5.00 uM dose counterparts among those 12 drugs.
    """
    a05 = meta_df[(meta_df["cell_line"] == "A549") & (meta_df["conc_um"].round(3) == 0.5) & (meta_df["moa_fine"] != "unclear")].copy()
    a05["u"] = [hash_u01("persephone-tahoe-cg-v1", d) for d in a05["drug"]]
    chosen_rows = []
    for mf, grp in a05.groupby("moa_fine"):
        chosen_rows.append(grp.sort_values("u").iloc[0])
    moa_picks = pd.DataFrame(chosen_rows).sort_values("u").head(12)

    a50 = meta_df[(meta_df["cell_line"] == "A549") & (meta_df["conc_um"].round(3) == 5.0) & (meta_df["drug"].isin(set(moa_picks["drug"])))].copy()
    a50["u"] = [hash_u01("persephone-tahoe-cg-v1", d) for d in a50["drug"]]
    dose_picks = a50.sort_values("u").head(4)
    cohort = pd.concat([moa_picks.drop(columns=["u"]), dose_picks.drop(columns=["u"])], ignore_index=True)
    return cohort


def run_split_comparison(
    train_idx: np.ndarray,
    test_idx: np.ndarray,
    X_feat: np.ndarray,
    Y_nan: np.ndarray,
    meta_df: pd.DataFrame,
    Y_zero_train_cache: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """
    Fits Mean-Shift, Ridge, Zo1SingleCellOperator, and 2-way AdaptiveRouter strictly on `train_idx`
    and evaluates on held-out `test_idx`.
    """
    Y_tr = np.nan_to_num(Y_nan[train_idx], nan=0.0).astype(np.float64)
    mean_tr = np.nanmean(Y_nan[train_idx], axis=0)
    mean_tr = np.nan_to_num(mean_tr, nan=0.0).astype(np.float64)

    n_te = len(test_idx)
    pred_mean = np.repeat(mean_tr[None, :], n_te, axis=0)

    ridge = Ridge(alpha=50.0, fit_intercept=True).fit(X_feat[train_idx], Y_tr)
    pred_ridge = ridge.predict(X_feat[test_idx])

    zo1 = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=None, rank_r=128, top_m=16, temperature=0.20, tau_reliability=0.30)
    zo1.fit(X_feat[train_idx], Y_tr)
    z_out = zo1.predict(X_feat[test_idx])
    pred_zo1 = z_out["predicted_delta"]
    rel_zo1 = z_out["reliability_scores"]

    res_mean, pm_arr, sm_arr = evaluate_predictions(pred_mean, Y_nan[test_idx], mean_tr)
    res_ridge, pr_arr, sr_arr = evaluate_predictions(pred_ridge, Y_nan[test_idx], mean_tr)
    res_zo1, pz_arr, sz_arr = evaluate_predictions(pred_zo1, Y_nan[test_idx], mean_tr, reliability=rel_zo1)
    res_zo1["abstain_rate"] = z_out["abstain_rate"]

    return {
        "n_train": int(len(train_idx)),
        "n_test": int(n_te),
        "models": {
            "Mean-Shift": res_mean,
            "Ridge-ChemMoA": res_ridge,
            "Zo1SingleCellOperator": res_zo1,
        },
        "paired_bootstrap_Zo1_vs_Ridge": {
            "pearson_delta": paired_bootstrap_delta(pz_arr, pr_arr),
            "systema_pearson": paired_bootstrap_delta(sz_arr, sr_arr),
        },
        "_arrays": {"pz": pz_arr, "pr": pr_arr, "sz": sz_arr, "sr": sr_arr},
    }


def load_cg_cache() -> Dict[Tuple[str, float, str], Dict[str, Any]]:
    cache: Dict[Tuple[str, float, str], Dict[str, Any]] = {}
    if not CG_CACHE_PATH.exists():
        return cache
    for line in CG_CACHE_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        key = (str(r["drug"]), round(float(r["conc_um"]), 4), str(r["cell_line"]))
        cache[key] = r
    return cache


def generate_cellgemma_cohort(
    cohort_df: pd.DataFrame,
    cg_snap: Path,
    tahoe_genes: Sequence[str],
    control: np.ndarray,
    decoder: Any,
    mean_delta: Dict[str, float],
    max_new_tokens: int = 2048,
) -> None:
    if CG_DEPS_PATH.exists() and str(CG_DEPS_PATH) not in sys.path:
        sys.path.insert(0, str(CG_DEPS_PATH))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = load_cg_cache()
    baseline = CG.mean_shift(control, tahoe_genes, mean_delta)

    pending = []
    for _, row in cohort_df.iterrows():
        key = (str(row["drug"]), round(float(row["conc_um"]), 4), str(row["cell_line"]))
        if key not in cache:
            pending.append(row)

    print(f"[CellGemma GPU] {len(cache)} cached, {len(pending)} pending out of {len(cohort_df)} cohort conditions.", flush=True)
    if not pending:
        return

    # Set max_new_tokens cleanly at module global for bounded A549 inference
    CG.MAX_NEW_TOKENS = int(max_new_tokens)
    t_load0 = time.time()
    gen = CG.Generator(CG.Generator.PRECISION_NF4_PLE_CPU)
    print(f"[CellGemma GPU] Model loaded in {time.time() - t_load0:.1f}s.", flush=True)

    with open(CG_CACHE_PATH, "a", encoding="utf-8") as fp:
        for idx, row in enumerate(pending, 1):
            drug = str(row["drug"])
            conc = float(row["conc_um"])
            cell = str(row["cell_line"])
            smiles = str(row["smiles"])
            pert = CG.drug_text(drug, smiles, conc)
            prompt = CG.build_prompt(pert, tahoe_genes, control, baseline)
            t0 = time.time()
            text, n_tok = gen.generate(prompt, seed=42 + idx)
            secs = round(time.time() - t0, 1)
            up, down = CG.parse_genes(text, tahoe_genes)
            rec = {
                "model_id": CG.MODEL_ID,
                "revision": CG.REVISION,
                "precision": CG.Generator.PRECISION_NF4_PLE_CPU,
                "max_new_tokens": int(max_new_tokens),
                "cell_line": cell,
                "drug": drug,
                "conc_um": round(conc, 4),
                "smiles": smiles,
                "seed": 42 + idx,
                "prompt_sha256": CG.prompt_hash(prompt),
                "new_tokens": n_tok,
                "seconds": secs,
                "text": text,
                "up": up,
                "down": down,
                "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            fp.write(json.dumps(rec) + "\n")
            fp.flush()
            print(f"  [{idx}/{len(pending)}] {drug} {conc}uM: {n_tok} tok in {secs}s (up={len(up)}, down={len(down)})", flush=True)


def run_benchmark(do_generate: bool = False, eval_splits_only: bool = False) -> int:
    t_start = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cg_snap, tahoe_snap = locate_cached_snapshots()
    controls = json.loads((cg_snap / "controls_sample.json").read_text(encoding="utf-8"))
    tahoe_genes = [g.upper() for g in controls["tahoe"]["genes"]]
    control, decoder, mean_delta = pseudobulk_control_a549(cg_snap, tahoe_genes)
    baseline_nat = CG.mean_shift(control, tahoe_genes, mean_delta)
    drug_meta = pd.read_parquet(DRUG_META_PATH)

    print("[1/5] Loading A549 Tahoe-100M shards (0..5)...", flush=True)
    meta_a549, genes_kept, Y_a549 = load_tahoe_conditions(tahoe_snap, tahoe_genes, A549_SHARDS, drug_meta, min_gene_coverage=0.85)
    print(f"  A549 aligned matrix: {Y_a549.shape} (drugs={meta_a549['drug'].nunique()})", flush=True)

    X_full, moa_vocab, tgt_vocab = encode_drug_features(meta_a549, include_moa=True)
    X_struct, _, _ = encode_drug_features(meta_a549, moa_vocab=moa_vocab, target_vocab=tgt_vocab, include_moa=False)

    # Split 1: Unseen Perturbation (5-fold grouped by drug across all 383 A549 conditions)
    print("[2/5] Evaluating Split 1 (Unseen Perturbation) & Split 2 (Unseen MoA)...", flush=True)
    gkf_drug = GroupKFold(n_splits=5)
    all_idx = np.arange(len(meta_a549))
    pz_s1, pr_s1, pm_s1 = [], [], []
    sz_s1, sr_s1 = [], []
    fold_s1 = []
    for tr, te in gkf_drug.split(all_idx, groups=meta_a549["drug"].to_numpy()):
        res_f = run_split_comparison(tr, te, X_full, Y_a549, meta_a549)
        fold_s1.append(res_f["models"])
        arr = res_f["_arrays"]
        pz_s1.extend(arr["pz"])
        pr_s1.extend(arr["pr"])
        sz_s1.extend(arr["sz"])
        sr_s1.extend(arr["sr"])

    def _avg_fold_metrics(folds: List[Dict[str, Dict[str, float]]]) -> Dict[str, Dict[str, float]]:
        out = {}
        for mname in folds[0]:
            keys = folds[0][mname].keys()
            out[mname] = {k: round(float(np.mean([f[mname][k] for f in folds])), 4) for k in keys}
        return out

    split1 = {
        "n_conditions": int(len(meta_a549)),
        "n_unique_drugs": int(meta_a549["drug"].nunique()),
        "models": _avg_fold_metrics(fold_s1),
        "paired_bootstrap_Zo1_vs_Ridge": {
            "pearson_delta": paired_bootstrap_delta(np.array(pz_s1), np.array(pr_s1)),
            "systema_pearson": paired_bootstrap_delta(np.array(sz_s1), np.array(sr_s1)),
        },
    }

    # Split 2: Unseen MoA / Mechanism (structure-only features; zero MoA/target columns)
    known_mask = (meta_a549["moa_fine"] != "unclear").to_numpy()
    idx_known = np.where(known_mask)[0]
    gkf_moa = GroupKFold(n_splits=5)
    fold_s2 = []
    pz_s2, pr_s2, sz_s2, sr_s2 = [], [], [], []
    for tr_sub, te_sub in gkf_moa.split(idx_known, groups=meta_a549.iloc[idx_known]["moa_fine"].to_numpy()):
        tr = idx_known[tr_sub]
        te = idx_known[te_sub]
        res_f = run_split_comparison(tr, te, X_struct, Y_a549, meta_a549)
        fold_s2.append(res_f["models"])
        arr = res_f["_arrays"]
        pz_s2.extend(arr["pz"])
        pr_s2.extend(arr["pr"])
        sz_s2.extend(arr["sz"])
        sr_s2.extend(arr["sr"])

    split2 = {
        "n_conditions_with_known_moa": int(len(idx_known)),
        "n_unique_moas": int(meta_a549.iloc[idx_known]["moa_fine"].nunique()),
        "models": _avg_fold_metrics(fold_s2),
        "paired_bootstrap_Zo1_vs_Ridge": {
            "pearson_delta": paired_bootstrap_delta(np.array(pz_s2), np.array(pr_s2)),
            "systema_pearson": paired_bootstrap_delta(np.array(sz_s2), np.array(sr_s2)),
        },
    }

    # Split 3: Unseen Dose Transport (A549)
    print("[3/5] Evaluating Split 3 (Unseen Dose) & Split 4 (Cross-Cell-Line Transport)...", flush=True)
    tr_hi = np.where(meta_a549["conc_um"] < 4.0)[0]
    te_hi = np.where(meta_a549["conc_um"] >= 4.0)[0]
    s3_hi = run_split_comparison(tr_hi, te_hi, X_full, Y_a549, meta_a549)
    s3_hi.pop("_arrays")

    tr_lo = np.where(meta_a549["conc_um"] > 0.1)[0]
    te_lo = np.where(meta_a549["conc_um"] <= 0.1)[0]
    s3_lo = run_split_comparison(tr_lo, te_lo, X_full, Y_a549, meta_a549)
    s3_lo.pop("_arrays")

    # Split 4: Cross-Cell-Line Transport (Fit on A549 0.05 uM -> Test on COLO 205, HT-29, SW480)
    meta_xcell, _, Y_xcell = load_tahoe_conditions(
        tahoe_snap, tahoe_genes, CROSS_CELL_SHARDS, drug_meta, allowed_genes=genes_kept
    )
    a05_mask = (meta_a549["conc_um"] <= 0.1).to_numpy()
    a05_meta = meta_a549[a05_mask].reset_index(drop=True)
    Y_a05 = Y_a549[a05_mask]
    X_a05, mv_x, tv_x = encode_drug_features(a05_meta, include_moa=True)
    X_xc, _, _ = encode_drug_features(meta_xcell, moa_vocab=mv_x, target_vocab=tv_x, include_moa=True)

    # Build combined train=A549_0.05uM, test=per target cell line
    Y_a05_tr = np.nan_to_num(Y_a05, nan=0.0).astype(np.float64)
    mean_a05 = np.nan_to_num(np.nanmean(Y_a05, axis=0), nan=0.0).astype(np.float64)
    ridge_xc = Ridge(alpha=50.0, fit_intercept=True).fit(X_a05, Y_a05_tr)
    zo1_xc = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=None, rank_r=128, top_m=16, temperature=0.20, tau_reliability=0.30)
    zo1_xc.fit(X_a05, Y_a05_tr)

    split4_cells = {}
    pz_all_xc, pr_all_xc, sz_all_xc, sr_all_xc = [], [], [], []
    for cl in sorted(meta_xcell["cell_line"].unique()):
        m = (meta_xcell["cell_line"] == cl).to_numpy()
        X_t = X_xc[m]
        Y_t = Y_xcell[m]
        pm = np.repeat(mean_a05[None, :], len(X_t), axis=0)
        pr = ridge_xc.predict(X_t)
        zo_t = zo1_xc.predict(X_t)
        pz = zo_t["predicted_delta"]
        rm, _, _ = evaluate_predictions(pm, Y_t, mean_a05)
        rr, pr_a, sr_a = evaluate_predictions(pr, Y_t, mean_a05)
        rz, pz_a, sz_a = evaluate_predictions(pz, Y_t, mean_a05, reliability=zo_t["reliability_scores"])
        rz["abstain_rate"] = zo_t["abstain_rate"]
        split4_cells[cl] = {"n_test": int(len(X_t)), "Mean-Shift": rm, "Ridge-ChemMoA": rr, "Zo1SingleCellOperator": rz}
        pz_all_xc.extend(pz_a)
        pr_all_xc.extend(pr_a)
        sz_all_xc.extend(sz_a)
        sr_all_xc.extend(sr_a)

    split4 = {
        "train_cohort": "A549 0.05 uM (N=187)",
        "target_cell_lines": split4_cells,
        "paired_bootstrap_Zo1_vs_Ridge_pooled": {
            "pearson_delta": paired_bootstrap_delta(np.array(pz_all_xc), np.array(pr_all_xc)),
            "systema_pearson": paired_bootstrap_delta(np.array(sz_all_xc), np.array(sr_all_xc)),
        },
    }

    # Head-to-Head Cohort with Official CellGemma-E4B + Adaptive Router
    cohort_df = select_cellgemma_head_to_head_cohort(meta_a549)
    if do_generate:
        print("[4/5] Generating Official google/cellgemma-e4b predictions on GPU...", flush=True)
        generate_cellgemma_cohort(cohort_df, cg_snap, tahoe_genes, control, decoder, mean_delta, max_new_tokens=2048)

    head_to_head = {"status": "GPU_CACHE_PENDING"}
    if not eval_splits_only:
        cg_cache = load_cg_cache()
        avail_rows = []
        for _, row in cohort_df.iterrows():
            key = (str(row["drug"]), round(float(row["conc_um"]), 4), str(row["cell_line"]))
            if key in cg_cache:
                avail_rows.append((row, cg_cache[key]))

        if len(avail_rows) == len(cohort_df):
            print(f"[5/5] Scoring Head-to-Head GPU Cohort (N={len(avail_rows)}) & Adaptive Router...", flush=True)
            held_drugs = set(cohort_df["drug"].astype(str))
            tr_h2h = np.where(~meta_a549["drug"].isin(held_drugs))[0]
            te_mask = meta_a549.apply(
                lambda r: (str(r["drug"]), round(float(r["conc_um"]), 4), str(r["cell_line"])) in {(str(x[0]["drug"]), round(float(x[0]["conc_um"]), 4), str(x[0]["cell_line"])) for x in avail_rows},
                axis=1,
            ).to_numpy()
            te_h2h = np.where(te_mask)[0]

            Y_tr_h = np.nan_to_num(Y_a549[tr_h2h], nan=0.0).astype(np.float64)
            mean_tr_h = np.nan_to_num(np.nanmean(Y_a549[tr_h2h], axis=0), nan=0.0).astype(np.float64)

            ridge_h = Ridge(alpha=50.0, fit_intercept=True).fit(X_full[tr_h2h], Y_tr_h)
            zo1_h = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=None, rank_r=128, top_m=16, temperature=0.20, tau_reliability=0.30)
            zo1_h.fit(X_full[tr_h2h], Y_tr_h)

            pred_mean_h = np.repeat(mean_tr_h[None, :], len(te_h2h), axis=0)
            pred_ridge_h = ridge_h.predict(X_full[te_h2h])
            zo_h = zo1_h.predict(X_full[te_h2h])
            pred_zo1_h = zo_h["predicted_delta"]

            # Reconstruct CellGemma natural-log shifts onto identical `genes_kept` aligned base-2 log2 ratio
            g_to_pos = {g: i for i, g in enumerate(tahoe_genes)}
            kept_idx_in_tahoe = [g_to_pos[g] for g in genes_kept]
            pred_cg_h = np.zeros((len(te_h2h), len(genes_kept)), dtype=np.float64)
            cg_secs = []
            cg_toks = []
            dose_list = []
            tgt_known = []
            for k_i, te_i in enumerate(te_h2h):
                r_m = meta_a549.iloc[te_i]
                key = (str(r_m["drug"]), round(float(r_m["conc_um"]), 4), str(r_m["cell_line"]))
                c_rec = cg_cache[key]
                cg_secs.append(float(c_rec["seconds"]))
                cg_toks.append(int(c_rec["new_tokens"]))
                dose_list.append(float(r_m["conc_um"]))
                tgt_known.append(1.0 if str(r_m["targets"]).strip() else 0.0)
                delta_nat = CG.reconstruct(c_rec["text"], tahoe_genes, control, baseline_nat, decoder)
                # Exact base-2 log fold change conversion: delta_log2 = delta_nat / ln(2)
                pred_cg_h[k_i] = delta_nat[kept_idx_in_tahoe] / math.log(2.0)

            Y_te_zero = np.nan_to_num(Y_a549[te_h2h], nan=0.0).astype(np.float64)
            router = AdaptiveCellularResponseRouter(l2_reg=2.0, tau_abstain=0.25, n_oof_folds=4)
            router_out = router.cross_fit_and_predict(
                pred_cg_h, pred_zo1_h, pred_ridge_h, Y_te_zero, zo_h["reliability_scores"], dose_list, tgt_known
            )
            pred_router_h = router_out["oof_predictions"]

            m_mean, p_mean, s_mean = evaluate_predictions(pred_mean_h, Y_a549[te_h2h], mean_tr_h)
            m_ridge, p_ridge, s_ridge = evaluate_predictions(pred_ridge_h, Y_a549[te_h2h], mean_tr_h)
            m_zo1, p_zo1, s_zo1 = evaluate_predictions(pred_zo1_h, Y_a549[te_h2h], mean_tr_h, reliability=zo_h["reliability_scores"])
            m_zo1["abstain_rate"] = zo_h["abstain_rate"]
            m_cg, p_cg, s_cg = evaluate_predictions(pred_cg_h, Y_a549[te_h2h], mean_tr_h)
            m_rtr, p_rtr, s_rtr = evaluate_predictions(pred_router_h, Y_a549[te_h2h], mean_tr_h, reliability=router_out["reliability_index"])
            m_rtr["abstain_rate"] = router_out["abstain_rate"]

            head_to_head = {
                "status": "COMPLETED",
                "n_held_out_conditions": int(len(te_h2h)),
                "n_train_a549_conditions": int(len(tr_h2h)),
                "cellgemma_inference_stats": {
                    "model_id": CG.MODEL_ID,
                    "revision": CG.REVISION,
                    "mean_seconds_per_prompt": round(float(np.mean(cg_secs)), 2),
                    "mean_new_tokens": round(float(np.mean(cg_toks)), 1),
                },
                "models": {
                    "Mean-Shift": m_mean,
                    "Ridge-ChemMoA": m_ridge,
                    "Zo1SingleCellOperator": m_zo1,
                    "Official-CellGemma-E4B": m_cg,
                    "AdaptiveCellularResponseRouter": m_rtr,
                },
                "router_mean_oof_weights": router_out["mean_weights"],
                "paired_bootstrap": {
                    "Zo1_vs_CellGemma_pearson": paired_bootstrap_delta(p_zo1, p_cg),
                    "Zo1_vs_CellGemma_systema": paired_bootstrap_delta(s_zo1, s_cg),
                    "Router_vs_Zo1_pearson": paired_bootstrap_delta(p_rtr, p_zo1),
                    "Router_vs_CellGemma_pearson": paired_bootstrap_delta(p_rtr, p_cg),
                    "Router_vs_Ridge_pearson": paired_bootstrap_delta(p_rtr, p_ridge),
                },
                "per_condition_details": [
                    {
                        "drug": str(meta_a549.iloc[te_i]["drug"]),
                        "conc_um": float(meta_a549.iloc[te_i]["conc_um"]),
                        "moa_fine": str(meta_a549.iloc[te_i]["moa_fine"]),
                        "pearson_cg": round(float(p_cg[k_i]), 4),
                        "pearson_zo1": round(float(p_zo1[k_i]), 4),
                        "pearson_ridge": round(float(p_ridge[k_i]), 4),
                        "pearson_router": round(float(p_rtr[k_i]), 4),
                        "router_weights": {
                            "cg": round(float(router_out["oof_weights"][k_i, 0]), 3),
                            "zo1": round(float(router_out["oof_weights"][k_i, 1]), 3),
                            "lin": round(float(router_out["oof_weights"][k_i, 2]), 3),
                        },
                    }
                    for k_i, te_i in enumerate(te_h2h)
                ],
                "epistemic_class": "EXPERIMENTAL_CANCER_MODEL",
                "clinical_translation_allowed": False,
            }

    runtime = round(time.time() - t_start, 2)
    payload = {
        "programme_id": "PERSEPHONE-CELLULAR-RESPONSE-BENCHMARK",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_seconds": runtime,
        "preregistration": "research/preregistration/cellular_response_programme.md",
        "epistemic_class": "EXPERIMENTAL_CANCER_MODEL",
        "clinical_translation_allowed": False,
        "dataset_manifest": {
            "source": "tahoebio/Tahoe-100M (measured pseudobulk DESeq2 log2FoldChange)",
            "a549_shards": list(A549_SHARDS),
            "cross_cell_shards": list(CROSS_CELL_SHARDS),
            "aligned_gene_count": int(len(genes_kept)),
            "official_zo1_hf_status": "dbrilli/zo1 HTTP 401 Restricted (GatedRepoError); arXiv:2612.04139 Sec 4 closed-form operator evaluated directly",
        },
        "split_1_unseen_perturbation_a549": split1,
        "split_2_unseen_moa_a549": split2,
        "split_3_unseen_dose_a549": {"escalate_to_5uM": s3_hi, "deescalate_to_0_05uM": s3_lo},
        "split_4_cross_cell_line_transport": split4,
        "head_to_head_gpu_cohort": head_to_head,
    }
    (OUT_DIR / "cellular_response_results.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    # Render clean Markdown Report
    md = [
        "# PERSEPHONE Cellular Response Intelligence Benchmark Report (`Tahoe-100M`)",
        "",
        f"- **Generated UTC:** `{payload['generated_utc']}` | **Runtime:** `{runtime:.2f}s`",
        f"- **Epistemic Boundary:** `EXPERIMENTAL_CANCER_MODEL` (`clinical_translation_allowed: False`)",
        f"- **Aligned Single-Cell Gene Vocabulary (`>=85%` measured coverage):** `{len(genes_kept)}` genes",
        f"- **Official `Zo-1` Checkpoint Note:** `huggingface.co/dbrilli/zo1` returns HTTP 401 (`GatedRepoError`); evaluated closed-form `Zo1SingleCellOperator` per `arXiv:2612.04139` Section 4.",
        "",
        f"## 1. Split 1 — Unseen Perturbation (Drug-Grouped 5-Fold CV on `A549`, `N={split1['n_conditions']}`)",
        "",
        "| Model | Pearson $\\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass | Risk-Cov 50% |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for mname, mv in split1["models"].items():
        md.append(f"| `{mname}` | `{mv['pearson_delta_mean']:.4f}` | `{mv['systema_pearson_mean']:.4f}` | `{mv['de_recall_at_50']:.4f}` | `{mv['sign_acc_top200']:.4f}` | `{mv['wasserstein_1d']:.4f}` | `{mv['risk_cov_pearson_50pct']:.4f}` |")
    pb1 = split1["paired_bootstrap_Zo1_vs_Ridge"]["systema_pearson"]
    md.extend([
        "",
        f"- **Paired Bootstrap (`Zo1SingleCellOperator vs Ridge`, Systema Pearson):** `{pb1['mean_diff']:+.4f}` (`CI95 [{pb1['ci95'][0]:+.4f}, {pb1['ci95'][1]:+.4f}]`).",
        "",
        f"## 2. Split 2 — Unseen MoA / Mechanism (Structure-Only Features, `{split2['n_conditions_with_known_moa']}` conditions across `{split2['n_unique_moas']}` MoAs)",
        "",
        "| Model | Pearson $\\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for mname, mv in split2["models"].items():
        md.append(f"| `{mname}` | `{mv['pearson_delta_mean']:.4f}` | `{mv['systema_pearson_mean']:.4f}` | `{mv['de_recall_at_50']:.4f}` | `{mv['sign_acc_top200']:.4f}` | `{mv['wasserstein_1d']:.4f}` |")
    md.extend([
        "",
        "## 3. Split 3 — Unseen Dose Transport (`A549`)",
        "",
        f"- **Dose Escalation (`{0.05}, {0.5} -> 5.0 uM`, `N={s3_hi['n_test']}`):** `Zo1` Pearson `{s3_hi['models']['Zo1SingleCellOperator']['pearson_delta_mean']:.4f}` vs `Ridge` `{s3_hi['models']['Ridge-ChemMoA']['pearson_delta_mean']:.4f}` vs `Mean-Shift` `{s3_hi['models']['Mean-Shift']['pearson_delta_mean']:.4f}` (Systema `{s3_hi['models']['Zo1SingleCellOperator']['systema_pearson_mean']:.4f}` vs Ridge `{s3_hi['models']['Ridge-ChemMoA']['systema_pearson_mean']:.4f}`).",
        f"- **Dose De-escalation (`{0.5}, {5.0} -> 0.05 uM`, `N={s3_lo['n_test']}`):** `Zo1` Pearson `{s3_lo['models']['Zo1SingleCellOperator']['pearson_delta_mean']:.4f}` vs `Ridge` `{s3_lo['models']['Ridge-ChemMoA']['pearson_delta_mean']:.4f}`.",
        "",
        "## 4. Split 4 — Cross-Cell-Line Zero-Shot Transport (`A549 0.05 uM` -> `COLO 205`, `HT-29`, `SW480`)",
        "",
        "| Target Cell Line | `N` | `Mean-Shift` Pearson | `Ridge` Pearson | `Zo1SingleCellOperator` Pearson | `Zo1` Systema |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for cl, cv in split4_cells.items():
        md.append(f"| `{cl}` | `{cv['n_test']}` | `{cv['Mean-Shift']['pearson_delta_mean']:.4f}` | `{cv['Ridge-ChemMoA']['pearson_delta_mean']:.4f}` | `{cv['Zo1SingleCellOperator']['pearson_delta_mean']:.4f}` | `{cv['Zo1SingleCellOperator']['systema_pearson_mean']:.4f}` |")
    if head_to_head.get("status") == "COMPLETED":
        md.extend([
            "",
            f"## 5. Head-to-Head Official `google/cellgemma-e4b` GPU Cohort (`A549`, `N={head_to_head['n_held_out_conditions']}`)",
            "",
            "| Model | Pearson $\\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass | Risk-Cov 50% |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ])
        for mname, mv in head_to_head["models"].items():
            md.append(f"| `{mname}` | `{mv['pearson_delta_mean']:.4f}` | `{mv['systema_pearson_mean']:.4f}` | `{mv['de_recall_at_50']:.4f}` | `{mv['sign_acc_top200']:.4f}` | `{mv['wasserstein_1d']:.4f}` | `{mv['risk_cov_pearson_50pct']:.4f}` |")
        rw = head_to_head["router_mean_oof_weights"]
        md.extend([
            "",
            f"- **Router Nested OOF Mean Weights:** `CellGemma-E4B={rw['CellGemma-E4B']}`, `Zo-1={rw['Zo-1-Operator']}`, `Ridge={rw['Linear-Ridge']}`.",
            f"- **Bootstrap `Zo1 vs CellGemma-E4B` (Pearson $\\Delta$):** `{head_to_head['paired_bootstrap']['Zo1_vs_CellGemma_pearson']['mean_diff']:+.4f}` (`CI95 {head_to_head['paired_bootstrap']['Zo1_vs_CellGemma_pearson']['ci95']}`).",
            f"- **Bootstrap `Router vs Zo1` (Pearson $\\Delta$):** `{head_to_head['paired_bootstrap']['Router_vs_Zo1_pearson']['mean_diff']:+.4f}` (`CI95 {head_to_head['paired_bootstrap']['Router_vs_Zo1_pearson']['ci95']}`).",
        ])
    (OUT_DIR / "CELLULAR_RESPONSE_BENCHMARK_REPORT.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Benchmark written to {OUT_DIR} in {runtime:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--generate", action="store_true", help="Run CellGemma-E4B GPU generation and score everything")
    p.add_argument("--eval-splits-only", action="store_true", help="Evaluate Splits 1-4 without CellGemma GPU")
    args = p.parse_args()
    raise SystemExit(run_benchmark(do_generate=args.generate, eval_splits_only=args.eval_splits_only))
