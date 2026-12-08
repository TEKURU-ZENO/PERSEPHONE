#!/usr/bin/env python3
"""
PERSEPHONE Cellular Response Intelligence Benchmark (`Workstreams A-D`)
on real measured `tahoebio/Tahoe-100M` single-cell pseudobulk differential expression.

Audit-hardened protocol:
  - Zero `nan_to_num(nan=0.0)` imputation: per-gene masked Ridge & masked Zo1SingleCellOperator.
  - Inside-training-fold gene panel selection (`>=85%` training coverage; plus complete-case sensitivity).
  - Cluster-level bootstrap (by compound `drug` on Unseen Perturbation, by `moa_fine` on Unseen MoA).
  - Independent Development-Cohort grouped-OOF router training -> frozen evaluation on untouched held-out drugs,
    plus outer Leave-One-Drug-Out & Leave-One-MoA-Out tests, and drug-grouped LODO for 3-way CellGemma routing.
  - Explicit `POTENTIALLY_TRAINING_EXPOSED_IN_TAHOE_100M` disclosure on official `google/cellgemma-e4b`.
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
    allowed_genes: Optional[List[str]] = None,
) -> Tuple[pd.DataFrame, List[str], np.ndarray]:
    """
    Loads ALL overlapping Tahoe-100M pseudobulk differential expression genes cleanly with NaN
    preserved (no global coverage pre-filtering and no zero imputation).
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

    raw["conc_r"] = raw["concentration"].astype(float).round(4)
    cell_counts = raw.groupby(["Cell_Name_Vevo", "drug", "conc_r"])["n_cells_trt"].max()
    piv = raw.pivot_table(index=["Cell_Name_Vevo", "drug", "conc_r"], columns="gu", values="log2FoldChange", aggfunc="mean")

    dm = drug_meta.dropna(subset=["canonical_smiles"]).set_index("drug")
    keep_idx = [idx for idx in piv.index if str(idx[1]) in dm.index]
    piv = piv.loc[keep_idx]

    if allowed_genes is None:
        genes_kept = [g for g in tahoe_genes if g in piv.columns]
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

        off = dim_fp
        X[r_idx, off + 0] = len(sm) / 100.0
        X[r_idx, off + 1] = sum(c.islower() for c in sm) / 30.0
        X[r_idx, off + 2] = sm.count("N") / 10.0
        X[r_idx, off + 3] = sm.count("O") / 10.0
        X[r_idx, off + 4] = (sm.count("F") + sm.count("Cl") + sm.count("Br")) / 5.0
        X[r_idx, off + 5] = sm.count("=") / 10.0
        X[r_idx, off + 6] = sm.count("(") / 15.0
        X[r_idx, off + 7] = sm.count("1") / 4.0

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


def fit_and_predict_masked_ridge(
    X_tr: np.ndarray,
    Y_tr_nan: np.ndarray,
    X_te: np.ndarray,
    alpha: float = 50.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Exact per-gene observed-row Ridge regression (fit_intercept=True, NO nan_to_num(nan=0.0)):
    Groups target genes sharing identical observed-row masks so each unique mask solves cleanly
    in dual Gram space `[N_obs x N_obs] + alpha I` strictly on finite measured observations!
    Returns `(pred_te [N_te, G], observed_train_mean [G])`.
    """
    X_tr64 = np.asarray(X_tr, dtype=np.float64)
    X_te64 = np.asarray(X_te, dtype=np.float64)
    M = np.isfinite(Y_tr_nan)
    n_tr, g_tot = Y_tr_nan.shape

    obs_counts = np.sum(M, axis=0)
    y_mean = np.zeros(g_tot, dtype=np.float64)
    has_y = obs_counts > 0
    Y_safe = np.where(M, Y_tr_nan, 0.0).astype(np.float64)
    y_mean[has_y] = np.sum(Y_safe[:, has_y], axis=0) / obs_counts[has_y]

    pred_te = np.repeat(y_mean[None, :], len(X_te64), axis=0)

    # Group gene columns by identical boolean observation masks
    pattern_cols: Dict[bytes, List[int]] = {}
    for g in range(g_tot):
        if obs_counts[g] < 5:
            continue
        key = M[:, g].tobytes()
        pattern_cols.setdefault(key, []).append(g)

    eye_cache: Dict[int, np.ndarray] = {}
    single_by_nobs: Dict[int, List[Tuple[np.ndarray, int]]] = {}
    multi_patterns: List[Tuple[np.ndarray, np.ndarray]] = []
    for key, cols in pattern_cols.items():
        m_vec = np.frombuffer(key, dtype=bool)
        n_obs = int(np.sum(m_vec))
        if len(cols) == 1:
            single_by_nobs.setdefault(n_obs, []).append((m_vec, cols[0]))
        else:
            multi_patterns.append((m_vec, np.array(cols, dtype=int)))

    for m_vec, cols_arr in multi_patterns:
        X_sub = X_tr64[m_vec]
        x_m = np.mean(X_sub, axis=0)
        Xc_tr = X_sub - x_m
        Xc_te = X_te64 - x_m
        Y_sub = Y_safe[m_vec][:, cols_arr]
        y_m = np.mean(Y_sub, axis=0)
        Yc = Y_sub - y_m[None, :]
        n_obs = len(X_sub)
        if n_obs not in eye_cache:
            eye_cache[n_obs] = alpha * np.eye(n_obs, dtype=np.float64)
        gram = Xc_tr @ Xc_tr.T + eye_cache[n_obs]
        dual = np.linalg.solve(gram, Yc)
        pred_te[:, cols_arr] = (Xc_te @ (Xc_tr.T @ dual)) + y_m[None, :]

    for n_obs, items in single_by_nobs.items():
        if n_obs not in eye_cache:
            eye_cache[n_obs] = alpha * np.eye(n_obs, dtype=np.float64)
        eye_mat = eye_cache[n_obs]
        for start in range(0, len(items), 64):
            chunk = items[start:start + 64]
            b_sz = len(chunk)
            cols_arr = np.array([c[1] for c in chunk], dtype=int)
            X_b = np.empty((b_sz, n_obs, X_tr64.shape[1]), dtype=np.float64)
            Y_b = np.empty((b_sz, n_obs, 1), dtype=np.float64)
            for bi, (m_v, col_i) in enumerate(chunk):
                X_b[bi] = X_tr64[m_v]
                Y_b[bi, :, 0] = Y_safe[m_v, col_i]
            x_m = np.mean(X_b, axis=1, keepdims=True)
            y_m = np.mean(Y_b, axis=1, keepdims=True)
            Xc_b = X_b - x_m
            Yc_b = Y_b - y_m
            G_b = np.matmul(Xc_b, np.swapaxes(Xc_b, 1, 2)) + eye_mat[None, :, :]
            dual_b = np.linalg.solve(G_b, Yc_b)
            W_b = np.matmul(np.swapaxes(Xc_b, 1, 2), dual_b)[:, :, 0]  # [B, D]
            bias_b = y_m[:, 0, 0] - np.sum(x_m[:, 0, :] * W_b, axis=1)
            pred_te[:, cols_arr] = (X_te64 @ W_b.T) + bias_b[None, :]

    return pred_te, y_mean


def evaluate_predictions(
    preds: np.ndarray,
    y_true_nan: np.ndarray,
    train_mean: np.ndarray,
    reliability: Optional[np.ndarray] = None,
) -> Tuple[Dict[str, float], np.ndarray, np.ndarray]:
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
        signs[i] = float(np.mean(np.sign(p[top200]) == np.sign(y[top200]))) if sp_std > 1e-9 else 0.5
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


def clustered_bootstrap_delta(
    a: np.ndarray,
    b: np.ndarray,
    clusters: Sequence[str],
    reps: int = 1000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Resamples clusters (compounds or MoA mechanisms) with replacement, never single dose rows."""
    rng = np.random.default_rng(seed)
    c_arr = np.asarray([str(x) for x in clusters])
    uniq = sorted(set(c_arr.tolist()))
    idx_by_c = {c: np.where(c_arr == c)[0] for c in uniq}
    k = len(uniq)
    diffs = np.empty(reps, dtype=np.float64)
    for r in range(reps):
        picked = rng.integers(0, k, size=k)
        rows = np.concatenate([idx_by_c[uniq[u]] for u in picked])
        diffs[r] = float(np.mean(a[rows] - b[rows]))
    return {
        "cluster_unit": "drug_or_moa_group",
        "n_clusters": int(k),
        "mean_diff": round(float(np.mean(a - b)), 4),
        "ci95": [round(float(np.percentile(diffs, 2.5)), 4), round(float(np.percentile(diffs, 97.5)), 4)],
        "bootstrap_reps": reps,
    }


def select_cellgemma_head_to_head_cohort(meta_df: pd.DataFrame) -> pd.DataFrame:
    a05 = meta_df[(meta_df["cell_line"] == "A549") & (meta_df["conc_um"].round(3) == 0.5) & (meta_df["moa_fine"] != "unclear")].copy()
    a05["u"] = [hash_u01("persephone-tahoe-cg-v1", d) for d in a05["drug"]]
    chosen_rows = []
    for _, grp in a05.groupby("moa_fine"):
        chosen_rows.append(grp.sort_values("u").iloc[0])
    moa_picks = pd.DataFrame(chosen_rows).sort_values("u").head(12)

    a50 = meta_df[(meta_df["cell_line"] == "A549") & (meta_df["conc_um"].round(3) == 5.0) & (meta_df["drug"].isin(set(moa_picks["drug"])))].copy()
    a50["u"] = [hash_u01("persephone-tahoe-cg-v1", d) for d in a50["drug"]]
    dose_picks = a50.sort_values("u").head(4)
    return pd.concat([moa_picks.drop(columns=["u"]), dose_picks.drop(columns=["u"])], ignore_index=True)


def run_split_comparison(
    train_idx: np.ndarray,
    test_idx: np.ndarray,
    X_feat: np.ndarray,
    Y_nan_all: np.ndarray,
    meta_df: pd.DataFrame,
    min_train_coverage: float = 0.85,
) -> Dict[str, Any]:
    """
    Inside-training-fold gene panel selection + mask-aware observed-row fitting:
      1. Select genes with `>=85%` measured coverage strictly inside `train_idx`.
      2. Fit Mean-Shift, Masked Ridge, and Masked Zo1SingleCellOperator using observed masks ONLY.
      3. Evaluate strictly on measured finite entries in `test_idx` + Complete-Case sensitivity (`100%` observed subset).
    """
    M_tr_all = np.isfinite(Y_nan_all[train_idx])
    fold_gene_mask = np.mean(M_tr_all, axis=0) >= min_train_coverage
    Y_tr = Y_nan_all[train_idx][:, fold_gene_mask]
    Y_te = Y_nan_all[test_idx][:, fold_gene_mask]
    M_tr = np.isfinite(Y_tr)

    pred_ridge, mean_tr = fit_and_predict_masked_ridge(X_feat[train_idx], Y_tr, X_feat[test_idx], alpha=50.0)
    pred_mean = np.repeat(mean_tr[None, :], len(test_idx), axis=0)

    zo1 = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=None, rank_r=128, top_m=16, temperature=0.20, tau_reliability=0.30)
    zo1.fit(X_feat[train_idx], Y_tr, observed_mask=M_tr)
    z_out = zo1.predict(X_feat[test_idx])
    pred_zo1 = z_out["predicted_delta"]
    rel_zo1 = z_out["reliability_scores"]

    res_mean, pm_arr, sm_arr = evaluate_predictions(pred_mean, Y_te, mean_tr)
    res_ridge, pr_arr, sr_arr = evaluate_predictions(pred_ridge, Y_te, mean_tr)
    res_zo1, pz_arr, sz_arr = evaluate_predictions(pred_zo1, Y_te, mean_tr, reliability=rel_zo1)
    res_zo1["abstain_rate"] = z_out["abstain_rate"]

    # Complete-case gene sensitivity (genes 100% finite across BOTH train & test inside this split)
    cc_mask = np.all(np.isfinite(Y_tr), axis=0) & np.all(np.isfinite(Y_te), axis=0)
    cc_n = int(np.sum(cc_mask))
    cc_summary = {"complete_case_genes": cc_n}
    if cc_n >= 200:
        r_cc, _, _ = evaluate_predictions(pred_ridge[:, cc_mask], Y_te[:, cc_mask], mean_tr[cc_mask])
        z_cc, _, _ = evaluate_predictions(pred_zo1[:, cc_mask], Y_te[:, cc_mask], mean_tr[cc_mask], reliability=rel_zo1)
        cc_summary.update({"Ridge_pearson": r_cc["pearson_delta_mean"], "Zo1_pearson": z_cc["pearson_delta_mean"], "Zo1_systema": z_cc["systema_pearson_mean"]})

    return {
        "n_train": int(len(train_idx)),
        "n_test": int(len(test_idx)),
        "n_fold_genes": int(np.sum(fold_gene_mask)),
        "models": {
            "Mean-Shift": res_mean,
            "Ridge-ChemMoA": res_ridge,
            "Zo1SingleCellOperator": res_zo1,
        },
        "complete_case_sensitivity": cc_summary,
        "paired_bootstrap_Zo1_vs_Ridge": {
            "pearson_delta": clustered_bootstrap_delta(pz_arr, pr_arr, meta_df.iloc[test_idx]["drug"].tolist()),
            "systema_pearson": clustered_bootstrap_delta(sz_arr, sr_arr, meta_df.iloc[test_idx]["drug"].tolist()),
        },
        "_arrays": {"pz": pz_arr, "pr": pr_arr, "sz": sz_arr, "sr": sr_arr, "pred_zo1": pred_zo1, "pred_ridge": pred_ridge, "rel_zo1": rel_zo1, "fold_gene_mask": fold_gene_mask},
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
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = load_cg_cache()
    baseline = CG.mean_shift(control, tahoe_genes, mean_delta)

    pending = [row for _, row in cohort_df.iterrows() if (str(row["drug"]), round(float(row["conc_um"]), 4), str(row["cell_line"])) not in cache]
    if not pending:
        return

    CG.MAX_NEW_TOKENS = int(max_new_tokens)
    gen = CG.Generator(CG.Generator.PRECISION_NF4_PLE_CPU)
    with open(CG_CACHE_PATH, "a", encoding="utf-8") as fp:
        for idx, row in enumerate(pending, 1):
            drug, conc, cell, smiles = str(row["drug"]), float(row["conc_um"]), str(row["cell_line"]), str(row["smiles"])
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


def _pool_metrics_from_folds(per_cond_list: List[np.ndarray], fold_dicts: List[Dict[str, Dict[str, float]]]) -> Dict[str, Any]:
    out = {"fold_macro_metrics": {}, "pooled_condition_metrics": {}}
    for mname in fold_dicts[0]:
        keys = fold_dicts[0][mname].keys()
        out["fold_macro_metrics"][mname] = {k: round(float(np.mean([f[mname][k] for f in fold_dicts])), 4) for k in keys}
    for mname, arr in per_cond_list.items():
        out["pooled_condition_metrics"][mname] = round(float(np.mean(arr)), 4)
    return out


def run_benchmark(do_generate: bool = False, eval_splits_only: bool = False) -> int:
    t_start = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cg_snap, tahoe_snap = locate_cached_snapshots()
    controls = json.loads((cg_snap / "controls_sample.json").read_text(encoding="utf-8"))
    tahoe_genes = [g.upper() for g in controls["tahoe"]["genes"]]
    control, decoder, mean_delta = pseudobulk_control_a549(cg_snap, tahoe_genes)
    baseline_nat = CG.mean_shift(control, tahoe_genes, mean_delta)
    drug_meta = pd.read_parquet(DRUG_META_PATH)

    print("[1/5] Loading A549 Tahoe-100M shards (all overlapping genes, zero nan_to_num imputation)...", flush=True)
    meta_a549, all_overlap_genes, Y_a549_all = load_tahoe_conditions(tahoe_snap, tahoe_genes, A549_SHARDS, drug_meta)
    print(f"  A549 raw aligned matrix: {Y_a549_all.shape} (drugs={meta_a549['drug'].nunique()})", flush=True)

    X_full, moa_vocab, tgt_vocab = encode_drug_features(meta_a549, include_moa=True)
    X_struct, _, _ = encode_drug_features(meta_a549, moa_vocab=moa_vocab, target_vocab=tgt_vocab, include_moa=False)

    # Split 1: Unseen Perturbation (Drug-Grouped 5-Fold CV with inside-fold gene panel selection)
    print("[2/5] Evaluating Split 1 (Unseen Perturbation) & Split 2 (Unseen MoA) with inside-fold gene selection...", flush=True)
    gkf_drug = GroupKFold(n_splits=5)
    all_idx = np.arange(len(meta_a549))
    pz_s1, pr_s1, pm_s1, sz_s1, sr_s1, clus_s1 = [], [], [], [], [], []
    fold_s1 = []
    fold_genes_counts_s1 = []
    for tr, te in gkf_drug.split(all_idx, groups=meta_a549["drug"].to_numpy()):
        res_f = run_split_comparison(tr, te, X_full, Y_a549_all, meta_a549)
        fold_s1.append(res_f["models"])
        fold_genes_counts_s1.append(res_f["n_fold_genes"])
        arr = res_f["_arrays"]
        pz_s1.extend(arr["pz"])
        pr_s1.extend(arr["pr"])
        sz_s1.extend(arr["sz"])
        sr_s1.extend(arr["sr"])
        clus_s1.extend(meta_a549.iloc[te]["drug"].tolist())

    def _avg_fold_metrics(folds: List[Dict[str, Dict[str, float]]]) -> Dict[str, Dict[str, float]]:
        out = {}
        for mname in folds[0]:
            keys = folds[0][mname].keys()
            out[mname] = {k: round(float(np.mean([f[mname][k] for f in folds])), 4) for k in keys}
        return out

    split1 = {
        "n_conditions": int(len(meta_a549)),
        "n_unique_drugs": int(meta_a549["drug"].nunique()),
        "inside_fold_gene_counts": fold_genes_counts_s1,
        "fold_macro_models": _avg_fold_metrics(fold_s1),
        "pooled_condition_pearson": {
            "Ridge-ChemMoA": round(float(np.mean(pr_s1)), 4),
            "Zo1SingleCellOperator": round(float(np.mean(pz_s1)), 4),
        },
        "pooled_condition_systema": {
            "Ridge-ChemMoA": round(float(np.mean(sr_s1)), 4),
            "Zo1SingleCellOperator": round(float(np.mean(sz_s1)), 4),
        },
        "paired_bootstrap_by_drug_Zo1_vs_Ridge": {
            "pearson_delta": clustered_bootstrap_delta(np.array(pz_s1), np.array(pr_s1), clus_s1),
            "systema_pearson": clustered_bootstrap_delta(np.array(sz_s1), np.array(sr_s1), clus_s1),
        },
    }

    # Split 2: Unseen MoA / Mechanism (structure-only features; clustered bootstrap by moa_fine)
    known_mask = (meta_a549["moa_fine"] != "unclear").to_numpy()
    idx_known = np.where(known_mask)[0]
    gkf_moa = GroupKFold(n_splits=5)
    fold_s2 = []
    pz_s2, pr_s2, sz_s2, sr_s2, clus_s2 = [], [], [], [], []
    for tr_sub, te_sub in gkf_moa.split(idx_known, groups=meta_a549.iloc[idx_known]["moa_fine"].to_numpy()):
        tr, te = idx_known[tr_sub], idx_known[te_sub]
        res_f = run_split_comparison(tr, te, X_struct, Y_a549_all, meta_a549)
        fold_s2.append(res_f["models"])
        arr = res_f["_arrays"]
        pz_s2.extend(arr["pz"])
        pr_s2.extend(arr["pr"])
        sz_s2.extend(arr["sz"])
        sr_s2.extend(arr["sr"])
        clus_s2.extend(meta_a549.iloc[te]["moa_fine"].tolist())

    split2 = {
        "n_conditions_with_known_moa": int(len(idx_known)),
        "n_unique_moas": int(meta_a549.iloc[idx_known]["moa_fine"].nunique()),
        "fold_macro_models": _avg_fold_metrics(fold_s2),
        "pooled_condition_pearson": {
            "Ridge-ChemMoA": round(float(np.mean(pr_s2)), 4),
            "Zo1SingleCellOperator": round(float(np.mean(pz_s2)), 4),
        },
        "pooled_condition_systema": {
            "Ridge-ChemMoA": round(float(np.mean(sr_s2)), 4),
            "Zo1SingleCellOperator": round(float(np.mean(sz_s2)), 4),
        },
        "paired_bootstrap_by_moa_Zo1_vs_Ridge": {
            "pearson_delta": clustered_bootstrap_delta(np.array(pz_s2), np.array(pr_s2), clus_s2),
            "systema_pearson": clustered_bootstrap_delta(np.array(sz_s2), np.array(sr_s2), clus_s2),
        },
    }

    # Split 3: Unseen Dose Transport
    print("[3/5] Evaluating Split 3 (Unseen Dose) & Split 4 (Cross-Cell-Line Transport)...", flush=True)
    s3_hi = run_split_comparison(np.where(meta_a549["conc_um"] < 4.0)[0], np.where(meta_a549["conc_um"] >= 4.0)[0], X_full, Y_a549_all, meta_a549)
    s3_hi.pop("_arrays")
    s3_lo = run_split_comparison(np.where(meta_a549["conc_um"] > 0.1)[0], np.where(meta_a549["conc_um"] <= 0.1)[0], X_full, Y_a549_all, meta_a549)
    s3_lo.pop("_arrays")

    # Split 4: Cross-Cell-Line Transport with inside-training gene panel (`A549 0.05 uM` >= 85% coverage)
    meta_xcell, _, Y_xcell_all = load_tahoe_conditions(tahoe_snap, tahoe_genes, CROSS_CELL_SHARDS, drug_meta, allowed_genes=all_overlap_genes)
    a05_mask = (meta_a549["conc_um"] <= 0.1).to_numpy()
    a05_meta = meta_a549[a05_mask].reset_index(drop=True)
    Y_a05_raw = Y_a549_all[a05_mask]
    s4_gene_mask = np.mean(np.isfinite(Y_a05_raw), axis=0) >= 0.85
    Y_a05 = Y_a05_raw[:, s4_gene_mask]
    X_a05, mv_x, tv_x = encode_drug_features(a05_meta, include_moa=True)
    X_xc, _, _ = encode_drug_features(meta_xcell, moa_vocab=mv_x, target_vocab=tv_x, include_moa=True)

    zo1_xc = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=None, rank_r=128, top_m=16, temperature=0.20, tau_reliability=0.30)
    zo1_xc.fit(X_a05, Y_a05, observed_mask=np.isfinite(Y_a05))

    split4_cells = {}
    pz_all_xc, pr_all_xc, sz_all_xc, sr_all_xc, clus_xc = [], [], [], [], []
    for cl in sorted(meta_xcell["cell_line"].unique()):
        m = (meta_xcell["cell_line"] == cl).to_numpy()
        X_t = X_xc[m]
        Y_t = Y_xcell_all[m][:, s4_gene_mask]
        pr, mean_a05 = fit_and_predict_masked_ridge(X_a05, Y_a05, X_t, alpha=50.0)
        pm = np.repeat(mean_a05[None, :], len(X_t), axis=0)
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
        clus_xc.extend(meta_xcell[m]["drug"].tolist())

    split4 = {
        "train_cohort": f"A549 0.05 uM (N={len(a05_meta)}, fold_genes={int(np.sum(s4_gene_mask))})",
        "target_cell_lines": split4_cells,
        "paired_bootstrap_by_drug_Zo1_vs_Ridge": {
            "pearson_delta": clustered_bootstrap_delta(np.array(pz_all_xc), np.array(pr_all_xc), clus_xc),
            "systema_pearson": clustered_bootstrap_delta(np.array(sz_all_xc), np.array(sr_all_xc), clus_xc),
        },
    }

    # Head-to-Head GPU Cohort + INDEPENDENT DEV-TRAINED FROZEN ROUTER + DRUG-GROUPED LODO/LOMO
    cohort_df = select_cellgemma_head_to_head_cohort(meta_a549)
    if do_generate:
        print("[4/5] Generating Official google/cellgemma-e4b predictions on GPU...", flush=True)
        generate_cellgemma_cohort(cohort_df, cg_snap, tahoe_genes, control, decoder, mean_delta, max_new_tokens=2048)

    head_to_head = {"status": "GPU_CACHE_PENDING"}
    if not eval_splits_only:
        cg_cache = load_cg_cache()
        avail_keys = {(str(r["drug"]), round(float(r["conc_um"]), 4), str(r["cell_line"])) for _, r in cohort_df.iterrows()}
        if all(k in cg_cache for k in avail_keys):
            print(f"[5/5] Scoring Untouched Held-Out Cohort (N={len(cohort_df)}) with Frozen Dev-Trained Router + Drug-Grouped LODO...", flush=True)
            held_drugs = set(cohort_df["drug"].astype(str))
            dev_idx = np.where(~meta_a549["drug"].isin(held_drugs))[0]
            te_mask = meta_a549.apply(
                lambda r: (str(r["drug"]), round(float(r["conc_um"]), 4), str(r["cell_line"])) in avail_keys, axis=1
            ).to_numpy()
            te_idx = np.where(te_mask)[0]

            # Select genes strictly on Development Cohort (`dev_idx`, zero test cohort inspection)
            dev_gene_mask = np.mean(np.isfinite(Y_a549_all[dev_idx]), axis=0) >= 0.85
            dev_genes = [all_overlap_genes[j] for j, keep in enumerate(dev_gene_mask) if keep]
            Y_dev = Y_a549_all[dev_idx][:, dev_gene_mask]
            Y_te = Y_a549_all[te_idx][:, dev_gene_mask]

            # A. Build strictly grouped OOF predictions on Development Cohort (`~171` dev drugs) to fit & FREEZE router!
            n_dev, g_dev = Y_dev.shape
            oof_dev_ridge = np.zeros((n_dev, g_dev), dtype=np.float64)
            oof_dev_zo1 = np.zeros((n_dev, g_dev), dtype=np.float64)
            oof_dev_rel = np.zeros(n_dev, dtype=np.float64)
            dev_gkf = GroupKFold(n_splits=5)
            dev_groups = meta_a549.iloc[dev_idx]["drug"].to_numpy()
            for d_tr, d_te in dev_gkf.split(np.arange(n_dev), groups=dev_groups):
                g_tr = dev_idx[d_tr]
                g_te = dev_idx[d_te]
                pr_d, _ = fit_and_predict_masked_ridge(X_full[g_tr], Y_a549_all[g_tr][:, dev_gene_mask], X_full[g_te], alpha=50.0)
                z_d = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=None, rank_r=128, top_m=16, temperature=0.20, tau_reliability=0.30)
                z_d.fit(X_full[g_tr], Y_a549_all[g_tr][:, dev_gene_mask], observed_mask=np.isfinite(Y_a549_all[g_tr][:, dev_gene_mask]))
                zo_d = z_d.predict(X_full[g_te])
                oof_dev_ridge[d_te] = pr_d
                oof_dev_zo1[d_te] = zo_d["predicted_delta"]
                oof_dev_rel[d_te] = zo_d["reliability_scores"]

            dev_doses = [float(meta_a549.iloc[i]["conc_um"]) for i in dev_idx]
            dev_tgt_flags = [1.0 if str(meta_a549.iloc[i]["targets"]).strip() else 0.0 for i in dev_idx]
            # Fit & freeze 2-Way AdaptiveRouter on Development OOF predictions ONLY (CG channel zeroed identically in train+test)
            frozen_dev_router = AdaptiveCellularResponseRouter(l2_reg=2.0, tau_abstain=0.25)
            frozen_dev_router.fit(
                np.zeros_like(oof_dev_zo1), oof_dev_zo1, oof_dev_ridge, Y_dev,
                oof_dev_rel, dev_doses, dev_tgt_flags, observed_mask=np.isfinite(Y_dev),
            )

            # B. Fit final base models on full Dev Cohort & predict ONCE on Untouched Held-Out Cohort
            pred_ridge_h, mean_dev_h = fit_and_predict_masked_ridge(X_full[dev_idx], Y_dev, X_full[te_idx], alpha=50.0)
            pred_mean_h = np.repeat(mean_dev_h[None, :], len(te_idx), axis=0)

            zo1_h = Zo1SingleCellOperator(mu_diag=0.1, lam_operator=None, rank_r=128, top_m=16, temperature=0.20, tau_reliability=0.30)
            zo1_h.fit(X_full[dev_idx], Y_dev, observed_mask=np.isfinite(Y_dev))
            zo_h = zo1_h.predict(X_full[te_idx])
            pred_zo1_h = zo_h["predicted_delta"]

            te_doses = [float(meta_a549.iloc[i]["conc_um"]) for i in te_idx]
            te_tgt_flags = [1.0 if str(meta_a549.iloc[i]["targets"]).strip() else 0.0 for i in te_idx]
            te_drugs = [str(meta_a549.iloc[i]["drug"]) for i in te_idx]

            frozen_res = frozen_dev_router.predict(
                np.zeros_like(pred_zo1_h), pred_zo1_h, pred_ridge_h,
                zo_h["reliability_scores"], te_doses, te_tgt_flags,
            )
            pred_frozen_router = frozen_res["predictions"]

            # Reconstruct Official CellGemma-E4B on identical `dev_genes` (ratio log2 fold-change; exposure noted)
            g_to_pos = {g: i for i, g in enumerate(tahoe_genes)}
            kept_idx_in_tahoe = [g_to_pos[g] for g in dev_genes]
            pred_cg_h = np.zeros((len(te_idx), len(dev_genes)), dtype=np.float64)
            cg_secs, cg_toks = [], []
            for k_i, te_i in enumerate(te_idx):
                r_m = meta_a549.iloc[te_i]
                key = (str(r_m["drug"]), round(float(r_m["conc_um"]), 4), str(r_m["cell_line"]))
                c_rec = cg_cache[key]
                cg_secs.append(float(c_rec["seconds"]))
                cg_toks.append(int(c_rec["new_tokens"]))
                delta_nat = CG.reconstruct(c_rec["text"], tahoe_genes, control, baseline_nat, decoder)
                pred_cg_h[k_i] = delta_nat[kept_idx_in_tahoe] / math.log(2.0)

            # C. Drug-grouped Leave-One-Drug-Out (12 drug groups) for 3-way routing including CellGemma-E4B
            router_lodo = AdaptiveCellularResponseRouter(l2_reg=2.0, tau_abstain=0.25, n_oof_folds=len(set(te_drugs)))
            lodo_3way = router_lodo.cross_fit_and_predict(
                pred_cg_h, pred_zo1_h, pred_ridge_h, Y_te,
                zo_h["reliability_scores"], te_doses, te_tgt_flags,
                groups=te_drugs, observed_mask=np.isfinite(Y_te),
            )
            pred_lodo_3way = lodo_3way["oof_predictions"]

            m_mean, p_mean, s_mean = evaluate_predictions(pred_mean_h, Y_te, mean_dev_h)
            m_ridge, p_ridge, s_ridge = evaluate_predictions(pred_ridge_h, Y_te, mean_dev_h)
            m_zo1, p_zo1, s_zo1 = evaluate_predictions(pred_zo1_h, Y_te, mean_dev_h, reliability=zo_h["reliability_scores"])
            m_zo1["abstain_rate"] = zo_h["abstain_rate"]
            m_cg, p_cg, s_cg = evaluate_predictions(pred_cg_h, Y_te, mean_dev_h)
            m_frz, p_frz, s_frz = evaluate_predictions(pred_frozen_router, Y_te, mean_dev_h, reliability=frozen_res["reliability_index"])
            m_frz["abstain_rate"] = frozen_res["abstain_rate"]
            m_3w, p_3w, s_3w = evaluate_predictions(pred_lodo_3way, Y_te, mean_dev_h, reliability=lodo_3way["reliability_index"])
            m_3w["abstain_rate"] = lodo_3way["abstain_rate"]

            # Outer Leave-One-Drug-Out & Leave-One-MoA-Out on Dev OOF
            dev_router_lodo = AdaptiveCellularResponseRouter(l2_reg=2.0, n_oof_folds=10).cross_fit_and_predict(
                np.zeros_like(oof_dev_zo1), oof_dev_zo1, oof_dev_ridge, Y_dev,
                oof_dev_rel, dev_doses, dev_tgt_flags, groups=dev_groups, observed_mask=np.isfinite(Y_dev),
            )
            dev_moas = [str(meta_a549.iloc[i]["moa_fine"]) for i in dev_idx]
            dev_router_lomo = AdaptiveCellularResponseRouter(l2_reg=2.0, n_oof_folds=8).cross_fit_and_predict(
                np.zeros_like(oof_dev_zo1), oof_dev_zo1, oof_dev_ridge, Y_dev,
                oof_dev_rel, dev_doses, dev_tgt_flags, groups=dev_moas, observed_mask=np.isfinite(Y_dev),
            )
            dev_mean_vec = np.zeros(g_dev, dtype=np.float64)
            m_d_zo, _, _ = evaluate_predictions(oof_dev_zo1, Y_dev, dev_mean_vec, reliability=oof_dev_rel)
            m_d_lodo, _, _ = evaluate_predictions(dev_router_lodo["oof_predictions"], Y_dev, dev_mean_vec, reliability=dev_router_lodo["reliability_index"])
            m_d_lomo, _, _ = evaluate_predictions(dev_router_lomo["oof_predictions"], Y_dev, dev_mean_vec, reliability=dev_router_lomo["reliability_index"])

            head_to_head = {
                "status": "COMPLETED",
                "n_held_out_conditions": int(len(te_idx)),
                "n_held_out_unique_drugs": int(len(set(te_drugs))),
                "n_dev_conditions": int(len(dev_idx)),
                "dev_selected_genes_count": int(len(dev_genes)),
                "cellgemma_exposure_disclosure": {
                    "model_id": CG.MODEL_ID,
                    "revision": CG.REVISION,
                    "exposure_status": "POTENTIALLY_TRAINING_EXPOSED_IN_TAHOE_100M",
                    "independent_zero_shot": False,
                    "mean_seconds_per_prompt": round(float(np.mean(cg_secs)), 2),
                    "mean_new_tokens": round(float(np.mean(cg_toks)), 1),
                    "note": "google/cellgemma-e4b is fine-tuned on Tahoe-100M without a public drug-level train/test exclusion manifest; results are NOT claimed as an unexposed zero-shot test.",
                },
                "models_on_untouched_test_cohort": {
                    "Mean-Shift": m_mean,
                    "Ridge-ChemMoA": m_ridge,
                    "Zo1SingleCellOperator": m_zo1,
                    "Frozen-Dev-Router-2Way": m_frz,
                    "Official-CellGemma-E4B-PotentiallyExposed": m_cg,
                    "DrugGrouped-LODO-Router-3Way": m_3w,
                },
                "frozen_dev_router_mean_weights": frozen_res["mean_weights"],
                "lodo_3way_router_mean_weights": lodo_3way["mean_weights"],
                "dev_outer_grouped_router_checks": {
                    "dev_Zo1_OOF_pearson": m_d_zo["pearson_delta_mean"],
                    "dev_Router_LODO_pearson": m_d_lodo["pearson_delta_mean"],
                    "dev_Router_LOMO_pearson": m_d_lomo["pearson_delta_mean"],
                },
                "paired_bootstrap_by_drug": {
                    "Zo1_vs_CellGemma_pearson": clustered_bootstrap_delta(p_zo1, p_cg, te_drugs),
                    "FrozenRouter_vs_Zo1_pearson": clustered_bootstrap_delta(p_frz, p_zo1, te_drugs),
                    "FrozenRouter_vs_Ridge_pearson": clustered_bootstrap_delta(p_frz, p_ridge, te_drugs),
                    "LODO3Way_vs_Zo1_pearson": clustered_bootstrap_delta(p_3w, p_zo1, te_drugs),
                },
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
            "missing_value_policy": "Observed-gene masking ONLY; zero nan_to_num(nan=0.0) in fitting or evaluation",
            "gene_panel_policy": "Selected inside each training fold (>=85% training coverage), never globally before splits",
            "official_zo1_hf_status": "dbrilli/zo1 HTTP 401 Restricted (GatedRepoError); arXiv:2612.04139 Sec 4 closed-form operator evaluated directly",
        },
        "split_1_unseen_perturbation_a549": split1,
        "split_2_unseen_moa_a549": split2,
        "split_3_unseen_dose_a549": {"escalate_to_5uM": s3_hi, "deescalate_to_0_05uM": s3_lo},
        "split_4_cross_cell_line_transport": split4,
        "head_to_head_gpu_cohort": head_to_head,
    }
    (OUT_DIR / "cellular_response_results.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    s1_m = split1["fold_macro_models"]
    s2_m = split2["fold_macro_models"]
    pb1 = split1["paired_bootstrap_by_drug_Zo1_vs_Ridge"]["systema_pearson"]
    pb2 = split2["paired_bootstrap_by_moa_Zo1_vs_Ridge"]["systema_pearson"]

    md = [
        "# PERSEPHONE Cellular Response Intelligence Benchmark Report (`Tahoe-100M`)",
        "",
        f"- **Generated UTC:** `{payload['generated_utc']}` | **Runtime:** `{runtime:.2f}s`",
        "- **Epistemic Boundary:** `EXPERIMENTAL_CANCER_MODEL` (`clinical_translation_allowed: False`)",
        "- **Audit Hardening:** Zero `nan_to_num(nan=0.0)` target imputation (exact observed-row masked Ridge & Zo-1); gene panels selected strictly inside each training fold; compound/MoA-clustered bootstrap; frozen dev-trained router evaluated once on untouched held-out drugs.",
        "- **Official `Zo-1` & `CellGemma` Disclosures:** `huggingface.co/dbrilli/zo1` returns HTTP 401 (`GatedRepoError`), so closed-form `Zo1SingleCellOperator` (`arXiv:2612.04139` Sec 4) is evaluated. `google/cellgemma-e4b` is `POTENTIALLY_TRAINING_EXPOSED_IN_TAHOE_100M` (not an independent zero-shot comparison).",
        "",
        f"## 1. Split 1 — Unseen Perturbation (Drug-Grouped 5-Fold CV on `A549`, `N={split1['n_conditions']}`, `{split1['n_unique_drugs']}` drugs)",
        "",
        f"- **Inside-Fold `>=85%` Gene Counts:** `{split1['inside_fold_gene_counts']}`",
        "",
        "| Model | Fold-Macro Pearson $\\Delta$ | Pooled Pearson $\\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| `Mean-Shift` | `{s1_m['Mean-Shift']['pearson_delta_mean']:.4f}` | `—` | `{s1_m['Mean-Shift']['systema_pearson_mean']:.4f}` | `{s1_m['Mean-Shift']['de_recall_at_50']:.4f}` | `{s1_m['Mean-Shift']['sign_acc_top200']:.4f}` | `{s1_m['Mean-Shift']['wasserstein_1d']:.4f}` |",
        f"| `Ridge-ChemMoA` | `{s1_m['Ridge-ChemMoA']['pearson_delta_mean']:.4f}` | `{split1['pooled_condition_pearson']['Ridge-ChemMoA']:.4f}` | `{s1_m['Ridge-ChemMoA']['systema_pearson_mean']:.4f}` | `{s1_m['Ridge-ChemMoA']['de_recall_at_50']:.4f}` | `{s1_m['Ridge-ChemMoA']['sign_acc_top200']:.4f}` | `{s1_m['Ridge-ChemMoA']['wasserstein_1d']:.4f}` |",
        f"| `Zo1SingleCellOperator` | `{s1_m['Zo1SingleCellOperator']['pearson_delta_mean']:.4f}` | `{split1['pooled_condition_pearson']['Zo1SingleCellOperator']:.4f}` | `{s1_m['Zo1SingleCellOperator']['systema_pearson_mean']:.4f}` | `{s1_m['Zo1SingleCellOperator']['de_recall_at_50']:.4f}` | `{s1_m['Zo1SingleCellOperator']['sign_acc_top200']:.4f}` | `{s1_m['Zo1SingleCellOperator']['wasserstein_1d']:.4f}` |",
        "",
        f"- **Drug-Clustered Bootstrap (`Zo1 vs Ridge`, Systema Pearson, `N={pb1['n_clusters']}` drug clusters):** `{pb1['mean_diff']:+.4f}` (`CI95 {pb1['ci95']}`).",
        "",
        f"## 2. Split 2 — Unseen MoA / Mechanism (Structure-Only Features, `{split2['n_conditions_with_known_moa']}` conditions across `{split2['n_unique_moas']}` MoAs)",
        "",
        "| Model | Fold-Macro Pearson $\\Delta$ | Pooled Pearson $\\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| `Mean-Shift` | `{s2_m['Mean-Shift']['pearson_delta_mean']:.4f}` | `—` | `{s2_m['Mean-Shift']['systema_pearson_mean']:.4f}` | `{s2_m['Mean-Shift']['de_recall_at_50']:.4f}` | `{s2_m['Mean-Shift']['sign_acc_top200']:.4f}` | `{s2_m['Mean-Shift']['wasserstein_1d']:.4f}` |",
        f"| `Ridge-ChemMoA` | `{s2_m['Ridge-ChemMoA']['pearson_delta_mean']:.4f}` | `{split2['pooled_condition_pearson']['Ridge-ChemMoA']:.4f}` | `{s2_m['Ridge-ChemMoA']['systema_pearson_mean']:.4f}` | `{s2_m['Ridge-ChemMoA']['de_recall_at_50']:.4f}` | `{s2_m['Ridge-ChemMoA']['sign_acc_top200']:.4f}` | `{s2_m['Ridge-ChemMoA']['wasserstein_1d']:.4f}` |",
        f"| `Zo1SingleCellOperator` | `{s2_m['Zo1SingleCellOperator']['pearson_delta_mean']:.4f}` | `{split2['pooled_condition_pearson']['Zo1SingleCellOperator']:.4f}` | `{s2_m['Zo1SingleCellOperator']['systema_pearson_mean']:.4f}` | `{s2_m['Zo1SingleCellOperator']['de_recall_at_50']:.4f}` | `{s2_m['Zo1SingleCellOperator']['sign_acc_top200']:.4f}` | `{s2_m['Zo1SingleCellOperator']['wasserstein_1d']:.4f}` |",
        "",
        f"- **MoA-Clustered Bootstrap (`Zo1 vs Ridge`, Systema Pearson, `N={pb2['n_clusters']}` MoAs):** `{pb2['mean_diff']:+.4f}` (`CI95 {pb2['ci95']}`).",
        "",
        "## 3. Split 3 — Unseen Dose Transport (`A549`)",
        "",
        f"- **Dose Escalation (`{0.05}, {0.5} -> 5.0 uM`, `N={s3_hi['n_test']}`):** `Zo1` Pearson `{s3_hi['models']['Zo1SingleCellOperator']['pearson_delta_mean']:.4f}` vs `Ridge` `{s3_hi['models']['Ridge-ChemMoA']['pearson_delta_mean']:.4f}` vs `Mean-Shift` `{s3_hi['models']['Mean-Shift']['pearson_delta_mean']:.4f}` (Complete-case `{s3_hi['complete_case_sensitivity']['complete_case_genes']}` genes: `Zo1={s3_hi['complete_case_sensitivity'].get('Zo1_pearson')}`, `Ridge={s3_hi['complete_case_sensitivity'].get('Ridge_pearson')}`).",
        f"- **Dose De-escalation (`{0.5}, {5.0} -> 0.05 uM`, `N={s3_lo['n_test']}`):** `Zo1` Pearson `{s3_lo['models']['Zo1SingleCellOperator']['pearson_delta_mean']:.4f}` vs `Ridge` `{s3_lo['models']['Ridge-ChemMoA']['pearson_delta_mean']:.4f}`.",
        "",
        "## 4. Split 4 — Cross-Cell-Line Zero-Shot Transport (`A549 0.05 uM` -> `COLO 205`, `HT-29`, `SW480`)",
        "",
        "| Target Cell Line | `N` | `Mean-Shift` Pearson | `Ridge` Pearson | `Zo1SingleCellOperator` Pearson | `Zo1` Systema |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for cl, cv in split4_cells.items():
        md.append(f"| `{cl}` | `{cv['n_test']}` | `{cv['Mean-Shift']['pearson_delta_mean']:.4f}` | `{cv['Ridge-ChemMoA']['pearson_delta_mean']:.4f}` | `{cv['Zo1SingleCellOperator']['pearson_delta_mean']:.4f}` | `{cv['Zo1SingleCellOperator']['systema_pearson_mean']:.4f}` |")
    if head_to_head.get("status") == "COMPLETED":
        hm = head_to_head["models_on_untouched_test_cohort"]
        pbs = head_to_head["paired_bootstrap_by_drug"]
        dv = head_to_head["dev_outer_grouped_router_checks"]
        md.extend([
            "",
            f"## 5. Untouched Held-Out Cohort (`N={head_to_head['n_held_out_conditions']}` conditions across `{head_to_head['n_held_out_unique_drugs']}` drugs; Dev=`{head_to_head['n_dev_conditions']}`)",
            "",
            "| Model | Pearson $\\Delta$ | Systema Pearson | DE Recall@50 | Sign Acc@200 | 1D Wass | Risk-Cov 50% |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ])
        for mname, mv in hm.items():
            md.append(f"| `{mname}` | `{mv['pearson_delta_mean']:.4f}` | `{mv['systema_pearson_mean']:.4f}` | `{mv['de_recall_at_50']:.4f}` | `{mv['sign_acc_top200']:.4f}` | `{mv['wasserstein_1d']:.4f}` | `{mv['risk_cov_pearson_50pct']:.4f}` |")
        md.extend([
            "",
            f"- **Frozen Dev-Trained Router Weights (`Zo1 + Ridge`, zero test label access):** `{head_to_head['frozen_dev_router_mean_weights']}`",
            f"- **Drug-Clustered Bootstrap `FrozenRouter vs Zo1`:** `{pbs['FrozenRouter_vs_Zo1_pearson']['mean_diff']:+.4f}` (`CI95 {pbs['FrozenRouter_vs_Zo1_pearson']['ci95']}`)",
            f"- **Drug-Clustered Bootstrap `Zo1 vs CellGemma-E4B (PotentiallyExposed)`:** `{pbs['Zo1_vs_CellGemma_pearson']['mean_diff']:+.4f}` (`CI95 {pbs['Zo1_vs_CellGemma_pearson']['ci95']}`)",
            f"- **Dev Outer Grouped Router Checks (`Zo1 OOF={dv['dev_Zo1_OOF_pearson']}`):** `LODO={dv['dev_Router_LODO_pearson']}`, `LOMO={dv['dev_Router_LOMO_pearson']}`.",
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
