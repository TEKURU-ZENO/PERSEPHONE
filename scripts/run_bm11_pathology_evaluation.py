#!/usr/bin/env python3
"""
Executes the Preregistered BM-11 Genuine Digital Pathology Evaluation:
- Preserves historical WDBC (tabular FNA), PCAWG (bulk RNA-seq), and HPA v25 (25 IHC reference rows)
  without overwriting `research/results/master_benchmark_portfolio.json`.
- Evaluates 4 model families (`Classical-Haralick-LBP`, `DenseNet121-PathCNN`, `PLIP-ViT-B32`,
  `PERSEPHONE-WSI-Heuristic` heuristic, and `PERSEPHONE-Pathology` physics+foundation fusion) across:
  * Task A: Patch-level tissue/tumour classification on held-out patients (`INTERNAL_PATIENT_TEST`)
  * Task B: Dense whole-ROI pixel-level tumour segmentation (`Dice`, `IoU`, `HD95` in px & um)
  * Task C1: Multi-institution external hospital generalisation (`EXTERNAL_SITE_TEST`: E2, EW, GM, LL, OL, S3)
  * Task C2: Independent non-TCGA European hospital/scanner colorectal transfer (`CRC-VAL-HE-7K`, 0% TCGA overlap)
- Computes 1,000-replicate patient-clustered paired bootstrap 95% CIs (`seed=20261205`) and enforces
  the preregistered +/- 0.020 superiority / non-inferiority decision rules.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
from PIL import Image
import pyarrow as pa
import pyarrow.ipc as ipc
from sklearn.metrics import average_precision_score, roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.python.compute.pathology.stain_foundation_fusion import (
    DenseNet121PathCNNExtractor,
    PLIPFoundationExtractor,
    PersephonePathologyFusion,
    SupervisedLinearHead,
    compute_brier_and_ece,
    compute_segmentation_metrics_on_valid_roi,
    extract_beer_lambert_physics_features,
    extract_classical_haralick_lbp_features,
    get_torch_device,
    score_persephone_wsi_heuristic_batch,
    upsample_coarse_grid_bilinear,
)
from backend.python.compute.pathology.wsi_engine import analyze_he_tile_rgb

MANIFEST_PATH = ROOT / "research" / "evidence_extensions" / "bm11_pathology" / "image_dataset_manifest.json"
PREREG_PATH = ROOT / "research" / "preregistration" / "bm11_digital_pathology.md"
BCSS_RGB_DIR = ROOT / "data" / "pathology_benchmarks" / "bcss" / "rgbs"
BCSS_MASK_DIR = ROOT / "data" / "pathology_benchmarks" / "bcss" / "masks"
KATHER_DIR = ROOT / "data" / "pathology_benchmarks" / "kather_val7k"
OUT_JSON = ROOT / "research" / "evidence_extensions" / "bm11_pathology" / "bm11_results.json"
OUT_MD = ROOT / "research" / "evidence_extensions" / "bm11_pathology" / "BM11_EXTERNAL_VALIDATION_REPORT.md"

NEOPLASTIC_CODES = (1, 19, 20)  # 1=invasive_tumor, 19=angioinvasion, 20=dcis
EXCLUDED_CODES = (0, 7, 15)     # 0=outside_roi, 7=exclude, 15=undetermined
BOOTSTRAP_REPS = 1000
RNG_SEED = 20261205


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_nonoverlapping_classification_tiles(
    rgb: np.ndarray,
    mask: np.ndarray,
    slide_meta: Dict[str, Any],
    tile_size: int = 224,
) -> List[Dict[str, Any]]:
    H, W = mask.shape
    valid = ~np.isin(mask, EXCLUDED_CODES)
    tumor = np.isin(mask, NEOPLASTIC_CODES)
    tiles: List[Dict[str, Any]] = []
    for y0 in range(0, H - tile_size + 1, tile_size):
        for x0 in range(0, W - tile_size + 1, tile_size):
            v_patch = valid[y0 : y0 + tile_size, x0 : x0 + tile_size]
            v_frac = float(np.mean(v_patch))
            if v_frac < 0.60:
                continue
            t_patch = tumor[y0 : y0 + tile_size, x0 : x0 + tile_size]
            t_frac = float(np.sum(t_patch & v_patch)) / max(1.0, float(np.sum(v_patch)))
            if t_frac >= 0.50:
                label = 1
            elif t_frac < 0.10:
                label = 0
            else:
                continue  # Ambiguous border tile (evaluated at pixel level in Task B)
            tiles.append(
                {
                    "rgb": rgb[y0 : y0 + tile_size, x0 : x0 + tile_size].copy(),
                    "label": label,
                    "tumor_fraction": round(t_frac, 4),
                    "patient_id": slide_meta["patient_id"],
                    "slide_roi_id": slide_meta["slide_roi_id"],
                    "institution_tss": slide_meta["institution_tss"],
                    "institution_name": slide_meta["institution_name"],
                    "histological_type": slide_meta["histological_type"],
                    "ajcc_stage": slide_meta["ajcc_stage"],
                    "split": slide_meta["split"],
                }
            )
    return tiles


def build_sliding_grid_coords(length: int, win: int = 224, stride: int = 112) -> List[int]:
    if length <= win:
        return [0]
    coords = list(range(0, length - win + 1, stride))
    if coords[-1] != length - win:
        coords.append(length - win)
    return coords


def classification_metrics(y_true: np.ndarray, y_prob: np.ndarray, threshold: float) -> Dict[str, Any]:
    y_t = np.asarray(y_true, dtype=int)
    y_p = np.asarray(y_prob, dtype=np.float64)
    auroc = float(roc_auc_score(y_t, y_p)) if len(np.unique(y_t)) > 1 else float("nan")
    auprc = float(average_precision_score(y_t, y_p)) if len(np.unique(y_t)) > 1 else float("nan")
    pred = (y_p >= threshold).astype(int)
    tp = int(np.sum((pred == 1) & (y_t == 1)))
    fn = int(np.sum((pred == 0) & (y_t == 1)))
    tn = int(np.sum((pred == 0) & (y_t == 0)))
    fp = int(np.sum((pred == 1) & (y_t == 0)))
    sens = float(tp) / max(1, tp + fn)
    spec = float(tn) / max(1, tn + fp)
    cal = compute_brier_and_ece(y_t, y_p)
    return {
        "n_tiles": int(len(y_t)),
        "n_pos": int(np.sum(y_t == 1)),
        "n_neg": int(np.sum(y_t == 0)),
        "threshold": round(float(threshold), 4),
        "auroc": round(auroc, 4),
        "auprc": round(auprc, 4),
        "sensitivity": round(sens, 4),
        "specificity": round(spec, 4),
        "brier": cal["brier"],
        "ece": cal["ece"],
    }


def paired_cluster_bootstrap_classification(
    y_true: np.ndarray,
    clusters: Sequence[str],
    prob_a: np.ndarray,
    prob_b: np.ndarray,
    n_boot: int = BOOTSTRAP_REPS,
    seed: int = RNG_SEED,
) -> Dict[str, Any]:
    rng = np.random.default_rng(seed)
    unique_clusters = np.array(sorted(set(clusters)))
    cluster_to_idx = {c: np.where(np.asarray(clusters) == c)[0] for c in unique_clusters}

    point_a = float(roc_auc_score(y_true, prob_a))
    point_b = float(roc_auc_score(y_true, prob_b))
    point_diff = point_a - point_b

    diffs: List[float] = []
    vals_a: List[float] = []
    vals_b: List[float] = []
    for _ in range(n_boot):
        sampled = rng.choice(unique_clusters, size=len(unique_clusters), replace=True)
        idx = np.concatenate([cluster_to_idx[c] for c in sampled])
        yt = y_true[idx]
        if len(np.unique(yt)) < 2:
            continue
        va = float(roc_auc_score(yt, prob_a[idx]))
        vb = float(roc_auc_score(yt, prob_b[idx]))
        vals_a.append(va)
        vals_b.append(vb)
        diffs.append(va - vb)

    return {
        "auroc_a": round(point_a, 4),
        "auroc_a_ci95": [round(float(np.percentile(vals_a, 2.5)), 4), round(float(np.percentile(vals_a, 97.5)), 4)],
        "auroc_b": round(point_b, 4),
        "auroc_b_ci95": [round(float(np.percentile(vals_b, 2.5)), 4), round(float(np.percentile(vals_b, 97.5)), 4)],
        "delta_auroc": round(point_diff, 4),
        "delta_ci95": [round(float(np.percentile(diffs, 2.5)), 4), round(float(np.percentile(diffs, 97.5)), 4)],
        "n_clusters": int(len(unique_clusters)),
        "bootstrap_valid_reps": len(diffs),
    }


def paired_slide_bootstrap_segmentation(
    dice_a: Sequence[float],
    dice_b: Sequence[float],
    n_boot: int = BOOTSTRAP_REPS,
    seed: int = RNG_SEED,
) -> Dict[str, Any]:
    rng = np.random.default_rng(seed)
    a = np.asarray(dice_a, dtype=np.float64)
    b = np.asarray(dice_b, dtype=np.float64)
    n = len(a)
    point_a = float(np.mean(a))
    point_b = float(np.mean(b))
    point_diff = point_a - point_b

    diffs = np.zeros(n_boot, dtype=np.float64)
    vals_a = np.zeros(n_boot, dtype=np.float64)
    vals_b = np.zeros(n_boot, dtype=np.float64)
    for i in range(n_boot):
        idx = rng.integers(0, n, size=n)
        vals_a[i] = float(np.mean(a[idx]))
        vals_b[i] = float(np.mean(b[idx]))
        diffs[i] = vals_a[i] - vals_b[i]

    return {
        "mean_dice_a": round(point_a, 4),
        "dice_a_ci95": [round(float(np.percentile(vals_a, 2.5)), 4), round(float(np.percentile(vals_a, 97.5)), 4)],
        "mean_dice_b": round(point_b, 4),
        "dice_b_ci95": [round(float(np.percentile(vals_b, 2.5)), 4), round(float(np.percentile(vals_b, 97.5)), 4)],
        "delta_dice": round(point_diff, 4),
        "delta_ci95": [round(float(np.percentile(diffs, 2.5)), 4), round(float(np.percentile(diffs, 97.5)), 4)],
        "n_patient_slides": n,
    }


def classify_verdict(delta: float, ci_low: float, ci_high: float, margin: float = 0.020) -> str:
    if delta >= margin and ci_low > 0.0:
        return "SUPERIORITY_DEMONSTRATED"
    if ci_low > -margin:
        return "NON_INFERIORITY_DEMONSTRATED"
    if ci_high < 0.0:
        return "BASELINE_RETAINED"
    return "NO_MEANINGFUL_DIFFERENCE"


def load_preserved_historical_bm11() -> Dict[str, Any]:
    mbp = json.loads((ROOT / "research" / "results" / "master_benchmark_portfolio.json").read_text(encoding="utf-8"))
    tn2 = json.loads((ROOT / "research" / "results" / "tumor_normal_v2_metrics.json").read_text(encoding="utf-8"))
    b_list = mbp.get("benchmarks", [])
    if isinstance(b_list, list):
        bm11_old = next((b for b in b_list if b.get("benchmark_id") == "BM-11-PATHOLOGY-CYTO-TISSUE"), {})
    else:
        bm11_old = b_list.get("BM-11-PATHOLOGY-CYTO-TISSUE", {})
    fresh_pcawg = tn2.get("fresh", {})
    return {
        "wdbc_tabular_fna": {
            "preserved_role": "Tabular breast-mass FNA nuclear morphometry classification (UCI WDBC, N=569; locked test N=114)",
            "does_not_prove": "Whole-slide histopathology image performance or multi-site scanner generalisation",
            "wdbc_locked_test_auroc": bm11_old.get("result", {}).get("wdbc_locked_test_auroc", 0.996),
        },
        "pcawg_molecular_rnaseq": {
            "preserved_role": "External molecular/transcriptomic tumour-vs-normal evidence (ICGC PCAWG RECA-EU N=100, LIRI-JP N=130)",
            "does_not_prove": "Histopathology H&E image generalisation (repaired reporting bug where master_benchmark_portfolio.json read wrong key and emitted {})",
            "reca_eu_persephone_balanced_call_rate": fresh_pcawg.get("KIRC (PCAWG RECA-EU)", {}).get("v2", {}).get("balanced_call_rate"),
            "reca_eu_baseline_balanced_call_rate": fresh_pcawg.get("KIRC (PCAWG RECA-EU)", {}).get("v1", {}).get("balanced_call_rate"),
            "liri_jp_persephone_balanced_call_rate": fresh_pcawg.get("LIHC (PCAWG LIRI-JP)", {}).get("v2", {}).get("balanced_call_rate"),
            "liri_jp_baseline_balanced_call_rate": fresh_pcawg.get("LIHC (PCAWG LIRI-JP)", {}).get("v1", {}).get("balanced_call_rate"),
            "pooled_difference_vs_v1": fresh_pcawg.get("difference", {}),
        },
        "hpa_v25_ihc_reference": {
            "preserved_role": "Small curated normal-tissue IHC reference lookup (Human Protein Atlas v25, 25 ERBB2 records)",
            "does_not_prove": "De-identified clinical histopathology slide classification or pixel segmentation",
            "records_verified": bm11_old.get("secondary_metrics", {}).get("hpa_v25_ihc_records_verified_for_ERBB2", 25),
        },
    }


FEAT_CACHE_DIR = ROOT / "data" / "pathology_benchmarks" / "feature_cache"


def extract_all_tile_features(
    tiles_rgb: Sequence[np.ndarray],
    dnet: DenseNet121PathCNNExtractor,
    plip: PLIPFoundationExtractor,
    *,
    mpp: float,
    cache_key: str | None = None,
) -> Dict[str, np.ndarray]:
    if cache_key:
        FEAT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cpath = FEAT_CACHE_DIR / f"{cache_key}.npz"
        if cpath.is_file():
            with np.load(cpath) as z:
                if int(z["n"]) == len(tiles_rgb):
                    return {k: z[k] for k in ("classical", "physics", "densenet", "plip_emb", "plip_proto", "plip_zs", "v2_0_prob")}

    X_cls = np.stack([extract_classical_haralick_lbp_features(t) for t in tiles_rgb], axis=0)
    X_phys = np.stack([extract_beer_lambert_physics_features(t) for t in tiles_rgb], axis=0)
    X_dnet = dnet.encode_tiles(tiles_rgb, batch_size=64)
    X_plip, X_proto, zs_prob = plip.encode_tiles(tiles_rgb, batch_size=64)
    v2_0_prob = score_persephone_wsi_heuristic_batch(tiles_rgb, microns_per_pixel=mpp)
    res = {
        "classical": X_cls,
        "physics": X_phys,
        "densenet": X_dnet,
        "plip_emb": X_plip,
        "plip_proto": X_proto,
        "plip_zs": zs_prob,
        "v2_0_prob": v2_0_prob,
    }
    if cache_key:
        np.savez_compressed(FEAT_CACHE_DIR / f"{cache_key}.npz", n=len(tiles_rgb), **res)
    return res


def main() -> int:
    t0 = time.time()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    actual_prereg_sha = sha256_file(PREREG_PATH)
    assert actual_prereg_sha == manifest["preregistration_sha256"], (
        f"Preregistration SHA mismatch! {actual_prereg_sha} != {manifest['preregistration_sha256']}"
    )

    preserved_hist = load_preserved_historical_bm11()
    device = get_torch_device()
    print(f"[BM-11] Running on device={device} | Preregistration SHA-256 verified: {actual_prereg_sha[:16]}...")

    dnet = DenseNet121PathCNNExtractor(device=device)
    plip = PLIPFoundationExtractor(device=device)

    bcss_slides = manifest["cohorts"]["bcss_tcga_brca_wsi"]["slides"]
    tiles_by_split: Dict[str, List[Dict[str, Any]]] = {
        "DEV_FIT": [],
        "INTERNAL_PATIENT_TEST": [],
        "EXTERNAL_SITE_TEST": [],
    }
    slide_arrays: Dict[str, Tuple[np.ndarray, np.ndarray, Dict[str, Any]]] = {}

    print("[1/5] Loading 45 BCSS whole-slide ROIs + pathologist masks and extracting 224x224 tiles...")
    for s_meta in bcss_slides:
        rgb_path = BCSS_RGB_DIR / s_meta["filename"]
        msk_path = BCSS_MASK_DIR / s_meta["filename"]
        assert sha256_file(rgb_path) == s_meta["rgb_sha256"], f"RGB SHA mismatch: {s_meta['filename']}"
        assert sha256_file(msk_path) == s_meta["mask_sha256"], f"Mask SHA mismatch: {s_meta['filename']}"

        with Image.open(rgb_path) as im_r, Image.open(msk_path) as im_m:
            rgb_arr = np.asarray(im_r.convert("RGB"), dtype=np.uint8)
            msk_arr = np.asarray(im_m, dtype=np.uint8)
            if msk_arr.ndim == 3:
                msk_arr = msk_arr[:, :, 0]

        slide_arrays[s_meta["slide_roi_id"]] = (rgb_arr, msk_arr, s_meta)
        extracted = extract_nonoverlapping_classification_tiles(rgb_arr, msk_arr, s_meta, tile_size=224)
        tiles_by_split[s_meta["split"]].extend(extracted)

    for sp_name, t_list in tiles_by_split.items():
        pos_c = sum(t["label"] for t in t_list)
        print(f"  Split {sp_name}: {len(t_list)} non-overlapping 224x224 tiles ({pos_c} tumour, {len(t_list)-pos_c} non-tumour)")

    print("[2/5] Extracting features and fitting all 4 model families strictly on DEV_FIT (24 patients)...")
    feats_fit = extract_all_tile_features(
        [t["rgb"] for t in tiles_by_split["DEV_FIT"]], dnet, plip, mpp=0.25, cache_key="split_DEV_FIT"
    )
    y_fit = np.array([t["label"] for t in tiles_by_split["DEV_FIT"]], dtype=int)
    grp_fit = [t["patient_id"] for t in tiles_by_split["DEV_FIT"]]

    head_classical = SupervisedLinearHead(random_state=RNG_SEED).fit(feats_fit["classical"], y_fit, grp_fit)
    head_densenet = SupervisedLinearHead(random_state=RNG_SEED).fit(feats_fit["densenet"], y_fit, grp_fit)
    head_plip = SupervisedLinearHead(random_state=RNG_SEED).fit(feats_fit["plip_emb"], y_fit, grp_fit)
    persephone_pathology = PersephonePathologyFusion(random_state=RNG_SEED).fit(
        feats_fit["physics"], feats_fit["plip_emb"], feats_fit["plip_proto"], feats_fit["plip_zs"], y_fit, grp_fit
    )

    # Calibrate Youden threshold for raw PERSEPHONE-WSI-Heuristic heuristic strictly on DEV_FIT
    best_j_v20, th_v20 = -2.0, 0.35
    for th in np.linspace(0.10, 0.80, 71):
        pred = (feats_fit["v2_0_prob"] >= th).astype(int)
        sens = np.sum((pred == 1) & (y_fit == 1)) / max(1, np.sum(y_fit == 1))
        spec = np.sum((pred == 0) & (y_fit == 0)) / max(1, np.sum(y_fit == 0))
        if (sens + spec - 1.0) > best_j_v20:
            best_j_v20 = float(sens + spec - 1.0)
            th_v20 = float(th)

    def predict_all_models(feat_dict: Dict[str, np.ndarray]) -> Dict[str, Tuple[np.ndarray, float]]:
        return {
            "Classical-Haralick-LBP": (head_classical.predict_proba(feat_dict["classical"]), head_classical.oof_threshold),
            "DenseNet121-PathCNN": (head_densenet.predict_proba(feat_dict["densenet"]), head_densenet.oof_threshold),
            "PLIP-ViT-B32": (head_plip.predict_proba(feat_dict["plip_emb"]), head_plip.oof_threshold),
            "PLIP-ZeroShot": (feat_dict["plip_zs"], 0.50),
            "PERSEPHONE-WSI-Heuristic": (feat_dict["v2_0_prob"], th_v20),
            "PERSEPHONE-Pathology": (
                persephone_pathology.predict_proba(
                    feat_dict["physics"], feat_dict["plip_emb"], feat_dict["plip_proto"], feat_dict["plip_zs"]
                ),
                persephone_pathology.oof_threshold,
            ),
        }

    # --- TASK A & TASK C1 (Patch Classification on Internal & Unseen External Hospitals) ---
    print("[3/5] Evaluating Task A (Internal Patient Holdout) & Task C1 (6 Unseen External Hospitals) Patch Classification...")
    patch_eval_results: Dict[str, Any] = {}
    raw_patch_probs: Dict[str, Dict[str, np.ndarray]] = {}

    for split_key in ("INTERNAL_PATIENT_TEST", "EXTERNAL_SITE_TEST"):
        t_list = tiles_by_split[split_key]
        feats = extract_all_tile_features(
            [t["rgb"] for t in t_list], dnet, plip, mpp=0.25, cache_key=f"split_{split_key}"
        )
        y_sp = np.array([t["label"] for t in t_list], dtype=int)
        clusters_sp = [t["patient_id"] for t in t_list]
        preds = predict_all_models(feats)
        raw_patch_probs[split_key] = {k: v[0] for k, v in preds.items()}

        model_table = {m_name: classification_metrics(y_sp, prob, th) for m_name, (prob, th) in preds.items()}
        ext_baselines = ["Classical-Haralick-LBP", "DenseNet121-PathCNN", "PLIP-ViT-B32"]
        strongest_bl = max(ext_baselines, key=lambda m: model_table[m]["auroc"])
        boot = paired_cluster_bootstrap_classification(
            y_sp, clusters_sp, preds["PERSEPHONE-Pathology"][0], preds[strongest_bl][0]
        )
        verdict = classify_verdict(boot["delta_auroc"], boot["delta_ci95"][0], boot["delta_ci95"][1])

        # Per-hospital subgroup metrics on EXTERNAL_SITE_TEST
        subgroups_by_hospital: Dict[str, Any] = {}
        if split_key == "EXTERNAL_SITE_TEST":
            for tss in sorted({t["institution_tss"] for t in t_list}):
                idx_h = np.array([i for i, t in enumerate(t_list) if t["institution_tss"] == tss], dtype=int)
                yh = y_sp[idx_h]
                inst_name = next(t["institution_name"] for t in t_list if t["institution_tss"] == tss)
                p_pers, th_pers = preds["PERSEPHONE-Pathology"]
                p_bl, th_bl = preds[strongest_bl]
                subgroups_by_hospital[tss] = {
                    "institution_name": inst_name,
                    "n_patients": len({t_list[i]["patient_id"] for i in idx_h}),
                    "n_tiles": int(len(idx_h)),
                    "n_pos": int(np.sum(yh == 1)),
                    "n_neg": int(np.sum(yh == 0)),
                    "persephone_pathology": classification_metrics(yh, p_pers[idx_h], th_pers),
                    "strongest_baseline": classification_metrics(yh, p_bl[idx_h], th_bl),
                }

        patch_eval_results[split_key] = {
            "n_patients": len(set(clusters_sp)),
            "n_tiles": int(len(y_sp)),
            "models": model_table,
            "strongest_external_baseline": strongest_bl,
            "paired_patient_bootstrap_vs_strongest": boot,
            "preregistered_verdict": verdict,
            "hospital_subgroups": subgroups_by_hospital,
        }

    # --- TASK B & TASK C1 (Dense Pixel-Level Whole-ROI Segmentation on Held-Out Slides) ---
    print("[4/5] Evaluating Task B & C1 Dense Whole-ROI Pixel Segmentation (Dice, IoU, HD95) on 21 Held-Out Slides...")
    held_out_slides = [
        s for s in bcss_slides if s["split"] in ("INTERNAL_PATIENT_TEST", "EXTERNAL_SITE_TEST")
    ]
    seg_records_by_split: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
        "INTERNAL_PATIENT_TEST": {},
        "EXTERNAL_SITE_TEST": {},
        "ALL_HELD_OUT_COMBINED": {},
    }
    seg_model_names = [
        "Classical-Haralick-LBP",
        "DenseNet121-PathCNN",
        "PLIP-ViT-B32",
        "PERSEPHONE-WSI-Heuristic",
        "PERSEPHONE-Pathology",
    ]
    for spk in seg_records_by_split:
        for mn in seg_model_names:
            seg_records_by_split[spk][mn] = []

    for idx_s, s_meta in enumerate(held_out_slides, 1):
        rgb_roi, msk_roi, _ = slide_arrays[s_meta["slide_roi_id"]]
        H, W = msk_roi.shape
        valid_mask = ~np.isin(msk_roi, EXCLUDED_CODES)
        gt_tumor = np.isin(msk_roi, NEOPLASTIC_CODES)

        ys = build_sliding_grid_coords(H, win=224, stride=112)
        xs = build_sliding_grid_coords(W, win=224, stride=112)
        grid_tiles: List[np.ndarray] = []
        for y0 in ys:
            for x0 in xs:
                grid_tiles.append(rgb_roi[y0 : y0 + 224, x0 : x0 + 224])

        g_feats = extract_all_tile_features(
            grid_tiles, dnet, plip, mpp=0.25, cache_key=f"seg_{s_meta['slide_roi_id']}"
        )
        g_preds = predict_all_models(g_feats)
        gh, gw = len(ys), len(xs)

        for mn in seg_model_names:
            prob_vec, th = g_preds[mn]
            coarse_grid = prob_vec.reshape(gh, gw)
            if mn == "PERSEPHONE-Pathology":
                dense_prob = persephone_pathology.refine_dense_roi_probability_map(coarse_grid, rgb_roi)
            else:
                dense_prob = upsample_coarse_grid_bilinear(coarse_grid, (H, W))
            pred_bin = dense_prob >= th
            m_seg = compute_segmentation_metrics_on_valid_roi(pred_bin, gt_tumor, valid_mask, microns_per_pixel=0.25)
            rec = {
                "slide_roi_id": s_meta["slide_roi_id"],
                "patient_id": s_meta["patient_id"],
                "institution_tss": s_meta["institution_tss"],
                "split": s_meta["split"],
                **m_seg,
            }
            seg_records_by_split[s_meta["split"]][mn].append(rec)
            seg_records_by_split["ALL_HELD_OUT_COMBINED"][mn].append(rec)
        if idx_s % 5 == 0 or idx_s == len(held_out_slides):
            print(f"  Segmented {idx_s}/{len(held_out_slides)} held-out whole-slide ROIs")

    segmentation_summary: Dict[str, Any] = {}
    for spk, by_model in seg_records_by_split.items():
        m_sum: Dict[str, Any] = {}
        for mn, recs in by_model.items():
            dices = [r["dice"] for r in recs]
            ious = [r["iou"] for r in recs]
            hd_px = [r["hd95_px"] for r in recs]
            hd_um = [r["hd95_um"] for r in recs]
            m_sum[mn] = {
                "n_slides": len(recs),
                "mean_dice": round(float(np.mean(dices)), 4),
                "median_dice": round(float(np.median(dices)), 4),
                "mean_iou": round(float(np.mean(ious)), 4),
                "median_iou": round(float(np.median(ious)), 4),
                "mean_hd95_px": round(float(np.mean(hd_px)), 2),
                "median_hd95_px": round(float(np.median(hd_px)), 2),
                "mean_hd95_um": round(float(np.mean(hd_um)), 2),
                "median_hd95_um": round(float(np.median(hd_um)), 2),
                "per_slide": recs,
            }
        ext_bls = ["Classical-Haralick-LBP", "DenseNet121-PathCNN", "PLIP-ViT-B32"]
        strongest_seg_bl = max(ext_bls, key=lambda m: m_sum[m]["mean_dice"])
        seg_boot = paired_slide_bootstrap_segmentation(
            [r["dice"] for r in by_model["PERSEPHONE-Pathology"]],
            [r["dice"] for r in by_model[strongest_seg_bl]],
        )
        seg_verdict = classify_verdict(seg_boot["delta_dice"], seg_boot["delta_ci95"][0], seg_boot["delta_ci95"][1])
        # drop verbose per_slide from combined summary to keep JSON concise, retain in split summaries
        if spk == "ALL_HELD_OUT_COMBINED":
            for mn in m_sum:
                m_sum[mn].pop("per_slide", None)
        segmentation_summary[spk] = {
            "models": m_sum,
            "strongest_external_baseline": strongest_seg_bl,
            "paired_slide_bootstrap_vs_strongest": seg_boot,
            "preregistered_verdict": seg_verdict,
        }

    # --- TASK C2 (Independent Non-TCGA European Scanner & Cross-Organ Cohort: CRC-VAL-HE-7K) ---
    print("[5/5] Evaluating Task C2 Cross-Scanner / Non-TCGA Transfer on NCT Heidelberg / Mannheim CRC-VAL-HE-7K (N=1,436)...")
    kather_file = KATHER_DIR / manifest["cohorts"]["crc_val_he_7k_mannheim"]["local_filename"]
    assert sha256_file(kather_file) == manifest["cohorts"]["crc_val_he_7k_mannheim"]["arrow_sha256"]
    with pa.memory_map(str(kather_file), "r") as src:
        k_tbl = ipc.open_stream(src).read_all()

    k_imgs_col = k_tbl["image"].to_pylist()
    k_labels_col = k_tbl["label_name"].to_pylist()
    k_ids_col = k_tbl["image_id"].to_pylist()

    bg_tiles: List[np.ndarray] = []
    tissue_tiles: List[np.ndarray] = []
    tissue_y: List[int] = []
    tissue_class_names: List[str] = []
    tissue_ids: List[str] = []

    for img_dict, lbl_name, img_id in zip(k_imgs_col, k_labels_col, k_ids_col):
        arr = np.asarray(Image.open(io.BytesIO(img_dict["bytes"])).convert("RGB"), dtype=np.uint8)
        if lbl_name == "background":
            bg_tiles.append(arr)
        else:
            tissue_tiles.append(arr)
            tissue_y.append(1 if lbl_name == "tumor" else 0)
            tissue_class_names.append(lbl_name)
            tissue_ids.append(str(img_id))

    # OOD Glass Refusal Gate evaluation on pure `background` patches
    bg_refused = sum(
        1 for t in bg_tiles if not analyze_he_tile_rgb(t, microns_per_pixel=0.50).get("domain_applicable", True)
    )
    tissue_accepted = sum(
        1 for t in tissue_tiles[:300] if analyze_he_tile_rgb(t, microns_per_pixel=0.50).get("domain_applicable", False)
    )

    k_feats = extract_all_tile_features(
        tissue_tiles, dnet, plip, mpp=0.50, cache_key="mannheim_crc_val7k"
    )
    k_preds = predict_all_models(k_feats)
    yk = np.asarray(tissue_y, dtype=int)

    k_model_table = {mn: classification_metrics(yk, prob, th) for mn, (prob, th) in k_preds.items()}
    ext_bls = ["Classical-Haralick-LBP", "DenseNet121-PathCNN", "PLIP-ViT-B32"]
    strongest_k_bl = max(ext_bls, key=lambda m: k_model_table[m]["auroc"])
    k_boot = paired_cluster_bootstrap_classification(
        yk, tissue_ids, k_preds["PERSEPHONE-Pathology"][0], k_preds[strongest_k_bl][0]
    )
    k_verdict = classify_verdict(k_boot["delta_auroc"], k_boot["delta_ci95"][0], k_boot["delta_ci95"][1])

    # Per-compartment specificity / false-positive rate on non-tumour colorectal tissue classes
    compartment_fp: Dict[str, Any] = {}
    p_pers_k, th_pers_k = k_preds["PERSEPHONE-Pathology"]
    p_bl_k, th_bl_k = k_preds[strongest_k_bl]
    for cname in sorted(set(tissue_class_names) - {"tumor"}):
        idx_c = np.array([i for i, c in enumerate(tissue_class_names) if c == cname], dtype=int)
        compartment_fp[cname] = {
            "n_patches": int(len(idx_c)),
            "persephone_pathology_false_positive_rate": round(float(np.mean(p_pers_k[idx_c] >= th_pers_k)), 4),
            "strongest_baseline_false_positive_rate": round(float(np.mean(p_bl_k[idx_c] >= th_bl_k)), 4),
            "persephone_v2_0_false_positive_rate": round(float(np.mean(k_preds["PERSEPHONE-WSI-Heuristic"][0][idx_c] >= th_v20)), 4),
        }

    mannheim_summary = {
        "institution": "National Center for Tumor Diseases (NCT) Biobank Heidelberg / University Medical Center Mannheim, Germany",
        "scanner_and_mpp": "Aperio ScanScope, 0.50 um/px (20x), native unnormalized H&E, Colorectal Adenocarcinoma",
        "tcga_overlap": 0,
        "training_exposure": "ZERO — all supervised heads fitted strictly on TCGA-BRCA DEV_FIT (0.25 um/px breast H&E)",
        "n_total_patches": len(k_imgs_col),
        "n_tissue_patches": int(len(yk)),
        "n_tumor_patches": int(np.sum(yk == 1)),
        "n_non_tumor_tissue_patches": int(np.sum(yk == 0)),
        "ood_glass_background_gate": {
            "n_background_glass_patches": len(bg_tiles),
            "background_refused_count": bg_refused,
            "background_refusal_rate": round(bg_refused / max(1, len(bg_tiles)), 4),
            "stained_tissue_acceptance_rate_sample300": round(tissue_accepted / min(300, len(tissue_tiles)), 4),
        },
        "models": k_model_table,
        "strongest_external_baseline": strongest_k_bl,
        "paired_bootstrap_vs_strongest": k_boot,
        "preregistered_verdict": k_verdict,
        "non_tumor_compartment_false_positive_rates": compartment_fp,
    }

    elapsed = round(time.time() - t0, 2)
    full_results = {
        "benchmark_id": "BM-11-PATHOLOGY-CYTO-TISSUE",
        "extension_id": "EXT-BM11-WSI",
        "baseline_frozen_commit": "d4630eef42a0e4020cb467bdee094309457156c5",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runtime_seconds": elapsed,
        "compute_device": str(device),
        "preregistration": {
            "path": "research/preregistration/bm11_digital_pathology.md",
            "sha256": actual_prereg_sha,
            "superiority_margin": 0.020,
            "non_inferiority_margin": -0.020,
            "bootstrap_replicates": BOOTSTRAP_REPS,
            "random_seed": RNG_SEED,
        },
        "preserved_historical_components": preserved_hist,
        "fitted_hyperparameters_dev_fit_only": {
            "n_dev_fit_patients": 24,
            "n_dev_fit_tiles": int(len(y_fit)),
            "classical_c": head_classical.selected_c,
            "classical_threshold": round(head_classical.oof_threshold, 4),
            "densenet121_c": head_densenet.selected_c,
            "densenet121_threshold": round(head_densenet.oof_threshold, 4),
            "plip_vit_b32_c": head_plip.selected_c,
            "plip_vit_b32_threshold": round(head_plip.oof_threshold, 4),
            "persephone_wsi_heuristic_threshold": round(th_v20, 4),
            "persephone_pathology_fusion_c": persephone_pathology.fusion_head.selected_c,
            "persephone_pathology_blend_weights": list(persephone_pathology.blend_weights),
            "persephone_pathology_threshold": round(persephone_pathology.oof_threshold, 4),
        },
        "task_a_internal_patient_patch_classification": patch_eval_results["INTERNAL_PATIENT_TEST"],
        "task_b_dense_roi_pixel_segmentation": {
            "internal_patient_test": segmentation_summary["INTERNAL_PATIENT_TEST"],
            "external_hospital_test": segmentation_summary["EXTERNAL_SITE_TEST"],
            "all_held_out_slides_combined": segmentation_summary["ALL_HELD_OUT_COMBINED"],
        },
        "task_c_external_site_and_scanner_generalisation": {
            "c1_unseen_tcga_hospitals_brca": patch_eval_results["EXTERNAL_SITE_TEST"],
            "c2_non_tcga_mannheim_heidelberg_crc": mannheim_summary,
        },
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(full_results, indent=2) + "\n", encoding="utf-8")

    # Render clear Markdown external validation report
    ta = full_results["task_a_internal_patient_patch_classification"]
    tb_ext = full_results["task_b_dense_roi_pixel_segmentation"]["external_hospital_test"]
    tb_all = full_results["task_b_dense_roi_pixel_segmentation"]["all_held_out_slides_combined"]
    tc1 = full_results["task_c_external_site_and_scanner_generalisation"]["c1_unseen_tcga_hospitals_brca"]
    tc2 = full_results["task_c_external_site_and_scanner_generalisation"]["c2_non_tcga_mannheim_heidelberg_crc"]

    lines = [
        "# BM-11 External Histopathology Image Validation Report",
        "",
        f"- **Baseline Frozen Commit:** `d4630eef42a0e4020cb467bdee094309457156c5` (untouched)",
        f"- **Preregistration:** `research/preregistration/bm11_digital_pathology.md` (`SHA-256: {actual_prereg_sha}`)",
        f"- **Image Provenance Manifest:** `research/evidence_extensions/bm11_pathology/image_dataset_manifest.json`",
        "",
        "## 1. Honest Separation of Legacy BM-11 Components",
        "",
        "| Component | Preserved Role | Historical Metric | What It Does NOT Prove |",
        "|---|---|---|---|",
        "| UCI WDBC (`N=569`, test `N=114`) | Tabular FNA nuclear morphometry | AUROC `0.9960` (parity with Logistic Regression `0.9960`) | Whole-slide H&E image performance |",
        "| ICGC PCAWG (`RECA-EU N=100`, `LIRI-JP N=130`) | Molecular bulk RNA-seq tumour/normal generalisation | Balanced call rate `0.9722` / `0.9537` (`+23.6` pts vs v1, 95% CI `[+21.5, +25.0]`) | Histopathology image generalisation |",
        "| Human Protein Atlas v25 (`25 ERBB2 rows`) | Normal-tissue IHC reference lookup | `25/25` verified rows | Clinical slide classification or segmentation |",
        "",
        "## 2. Task A & Task C1 — Multi-Institution TCGA-BRCA H&E Patch Classification (`224x224`, `0.25 um/px`)",
        "",
        "### Held-Out Unseen External Hospitals (`E2, EW, GM, LL, OL, S3` — 14 patients, 0% hospital overlap with training)",
        "",
        "| Model | AUROC | AUPRC | Sensitivity | Specificity | Brier | ECE |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for mn, mv in tc1["models"].items():
        lines.append(
            f"| `{mn}` | `{mv['auroc']:.4f}` | `{mv['auprc']:.4f}` | `{mv['sensitivity']:.4f}` | `{mv['specificity']:.4f}` | `{mv['brier']:.4f}` | `{mv['ece']:.4f}` |"
        )
    b_c1 = tc1["paired_patient_bootstrap_vs_strongest"]
    lines.extend([
        "",
        f"- **Strongest External Baseline (Unseen Hospitals):** `{tc1['strongest_external_baseline']}` (`AUROC {b_c1['auroc_b']:.4f}`, 95% CI `{b_c1['auroc_b_ci95']}`)",
        f"- **PERSEPHONE-Pathology:** `AUROC {b_c1['auroc_a']:.4f}` (95% CI `{b_c1['auroc_a_ci95']}`), $\\Delta = {b_c1['delta_auroc']:+.4f}$ (95% patient-clustered CI `{b_c1['delta_ci95']}`)",
        f"- **Task C1 Verdict:** **`{tc1['preregistered_verdict']}`**",
        f"- **Task A (Internal Patient Holdout, 7 patients, {ta['n_tiles']} tiles) Verdict:** **`{ta['preregistered_verdict']}`** (`PERSEPHONE-Pathology` AUROC `{ta['models']['PERSEPHONE-Pathology']['auroc']:.4f}` vs `{ta['strongest_external_baseline']}` `{ta['models'][ta['strongest_external_baseline']]['auroc']:.4f}`, $\\Delta = {ta['paired_patient_bootstrap_vs_strongest']['delta_auroc']:+.4f}$, 95% CI `{ta['paired_patient_bootstrap_vs_strongest']['delta_ci95']}`)",
        "",
        "## 3. Task B — Dense Whole-Slide ROI Pixel Segmentation (Pathologist 22-Class Masks)",
        "",
        "### Held-Out External Hospitals (`N=14` whole-slide ROIs) & All Held-Out Slides (`N=21` whole-slide ROIs)",
        "",
        "| Model | External Hospital Mean Dice | External Mean IoU | External Mean HD95 (px / um) | All Held-Out (N=21) Mean Dice | All Held-Out Mean HD95 (um) |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for mn in seg_model_names:
        me = tb_ext["models"][mn]
        ma = tb_all["models"][mn]
        lines.append(
            f"| `{mn}` | `{me['mean_dice']:.4f}` | `{me['mean_iou']:.4f}` | `{me['mean_hd95_px']:.1f} px / {me['mean_hd95_um']:.1f} um` | `{ma['mean_dice']:.4f}` | `{ma['mean_hd95_um']:.1f} um` |"
        )
    b_seg = tb_ext["paired_slide_bootstrap_vs_strongest"]
    lines.extend([
        "",
        f"- **Strongest External Segmentation Baseline (Unseen Hospitals):** `{tb_ext['strongest_external_baseline']}` (`Mean Dice {b_seg['mean_dice_b']:.4f}`, 95% CI `{b_seg['dice_b_ci95']}`)",
        f"- **PERSEPHONE-Pathology:** `Mean Dice {b_seg['mean_dice_a']:.4f}` (95% CI `{b_seg['dice_a_ci95']}`), $\\Delta\\text{{Dice}} = {b_seg['delta_dice']:+.4f}$ (95% slide-clustered CI `{b_seg['delta_ci95']}`)",
        f"- **Task B Verdict (External Hospital Segmentation):** **`{tb_ext['preregistered_verdict']}`**",
        "",
        "## 4. Task C2 — Independent Non-TCGA European Scanner & Cross-Organ Transfer (`CRC-VAL-HE-7K`, Heidelberg/Mannheim)",
        "",
        "- **Zero-retraining cross-cancer / cross-scanner transfer:** Models fitted strictly on TCGA-BRCA (`0.25 um/px`, Reinhard H&E) evaluated directly on `1,436` unnormalized colorectal H&E patches (`0.50 um/px`, NCT Heidelberg / Mannheim, **0% TCGA overlap**).",
        f"- **Deterministic OOD Glass Background Gate:** Refused `{tc2['ood_glass_background_gate']['background_refused_count']}/{tc2['ood_glass_background_gate']['n_background_glass_patches']}` (`{tc2['ood_glass_background_gate']['background_refusal_rate']*100:.1f}%`) pure background tiles while accepting `{tc2['ood_glass_background_gate']['stained_tissue_acceptance_rate_sample300']*100:.1f}%` of stained tissue tiles.",
        "",
        "| Model | AUROC | AUPRC | Sensitivity | Specificity | Brier | ECE |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for mn, mv in tc2["models"].items():
        lines.append(
            f"| `{mn}` | `{mv['auroc']:.4f}` | `{mv['auprc']:.4f}` | `{mv['sensitivity']:.4f}` | `{mv['specificity']:.4f}` | `{mv['brier']:.4f}` | `{mv['ece']:.4f}` |"
        )
    b_c2 = tc2["paired_bootstrap_vs_strongest"]
    lines.extend([
        "",
        f"- **Strongest External Baseline (Mannheim Cross-Scanner):** `{tc2['strongest_external_baseline']}` (`AUROC {b_c2['auroc_b']:.4f}`, 95% CI `{b_c2['auroc_b_ci95']}`)",
        f"- **PERSEPHONE-Pathology:** `AUROC {b_c2['auroc_a']:.4f}` (95% CI `{b_c2['auroc_a_ci95']}`), $\\Delta = {b_c2['delta_auroc']:+.4f}$ (95% CI `{b_c2['delta_ci95']}`)",
        f"- **Task C2 Verdict:** **`{tc2['preregistered_verdict']}`**",
        "",
    ])
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n=== BM-11 SUMMARY ===")
    print(f"Task A  (Internal Patient Patch Classification): {ta['preregistered_verdict']} | AUROC={ta['models']['PERSEPHONE-Pathology']['auroc']:.4f} vs {ta['strongest_external_baseline']}={ta['models'][ta['strongest_external_baseline']]['auroc']:.4f} (delta={ta['paired_patient_bootstrap_vs_strongest']['delta_auroc']:+.4f}, CI={ta['paired_patient_bootstrap_vs_strongest']['delta_ci95']})")
    print(f"Task B  (External Hospital Dense Segmentation) : {tb_ext['preregistered_verdict']} | Dice={tb_ext['models']['PERSEPHONE-Pathology']['mean_dice']:.4f} vs {tb_ext['strongest_external_baseline']}={tb_ext['models'][tb_ext['strongest_external_baseline']]['mean_dice']:.4f} (delta={b_seg['delta_dice']:+.4f}, CI={b_seg['delta_ci95']})")
    print(f"Task C1 (Unseen TCGA Hospitals Patch Classif.) : {tc1['preregistered_verdict']} | AUROC={b_c1['auroc_a']:.4f} vs {tc1['strongest_external_baseline']}={b_c1['auroc_b']:.4f} (delta={b_c1['delta_auroc']:+.4f}, CI={b_c1['delta_ci95']})")
    print(f"Task C2 (Non-TCGA Mannheim Cross-Scanner CRC)  : {tc2['preregistered_verdict']} | AUROC={b_c2['auroc_a']:.4f} vs {tc2['strongest_external_baseline']}={b_c2['auroc_b']:.4f} (delta={b_c2['delta_auroc']:+.4f}, CI={b_c2['delta_ci95']})")
    print(f"Wrote {OUT_JSON.relative_to(ROOT)} and {OUT_MD.relative_to(ROOT)} in {elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
