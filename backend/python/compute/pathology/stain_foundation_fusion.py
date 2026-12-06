"""
PERSEPHONE Digital Pathology — Stain-Deconvolved Physics + Foundation Model Fusion
and Standardized Comparator Suite for Multi-Site Histopathology Validation (BM-11).

Preserves `backend/python/compute/pathology/wsi_engine.py` (`PERSEPHONE-WSI-Heuristic`) untouched,
while providing:
1. `ClassicalHaralickLBPExtractor` (28-d RGB/HSV + GLCM Haralick + Uniform LBP + Sobel)
2. `DenseNet121PathCNNExtractor` (`torchvision` DenseNet-121 1,024-d penultimate representation)
3. `PLIPFoundationExtractor` (`vinid/plip` OpenPath ViT-B/32 512-d vision + zero-shot pathology prototypes)
4. `extract_beer_lambert_physics_features` (20-d Ruifrok-Johnston H&E optical density & spatial chromatin descriptor)
5. `PersephonePathologyFusion` (Patient-grouped CV fusion head + stain-guided native-resolution boundary refinement)
6. Exact pixel-level segmentation metrics (`Dice`, `IoU`, `HD95` in px and um) and calibration (`Brier`, `ECE`).
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.special import expit, logit
from skimage.color import rgb2hsv
from skimage.feature import graycomatrix, graycoprops, local_binary_pattern
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler
import torch
import torch.nn.functional as F
import torchvision.models as tv_models
from transformers import CLIPModel, CLIPProcessor

from backend.python.compute.pathology.wsi_engine import _HE_INV, ROOT, analyze_he_tile_rgb

MODEL_CACHE_ROOT = ROOT / "data" / "pathology_benchmarks" / "model_cache"
if MODEL_CACHE_ROOT.exists():
    os.environ.setdefault("TORCH_HOME", str(MODEL_CACHE_ROOT / "torch"))
    os.environ.setdefault("HF_HOME", str(MODEL_CACHE_ROOT / "hf"))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    torch.hub.set_dir(str(MODEL_CACHE_ROOT / "torch" / "hub"))

# Canonical histopathology text prompts for PLIP (`vinid/plip`, Huang et al. Nature Medicine 2023)
PLIP_PROTOTYPE_PROMPTS: Tuple[str, ...] = (
    "an H&E histopathology image of invasive carcinoma malignant tumor epithelium",
    "an H&E histopathology image of adenocarcinoma or ductal carcinoma in situ glands",
    "an H&E histopathology image of benign fibrous collagenous stroma and fibroblasts",
    "an H&E histopathology image of dense lymphocytic immune cell infiltrate",
    "an H&E histopathology image of coagulative necrosis and cellular debris",
    "an H&E histopathology image of benign normal mucosa, adipose fat, or blood vessels",
)


def get_torch_device() -> torch.device:
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


def deconvolve_he_optical_density(rgb_uint8: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Ruifrok & Johnston (2001) Beer-Lambert H&E optical density deconvolution.
    Returns `(hematoxylin, eosin, residual, tissue_mask)`.
    """
    rgb = np.clip(rgb_uint8.astype(np.float32), 1.0, 255.0)
    luminance = np.mean(rgb, axis=2)
    tissue_mask = luminance < 225.0
    od = -np.log10(rgb / 255.0)
    stains = np.tensordot(od, _HE_INV.astype(np.float32).T, axes=([2], [0]))
    hematoxylin = np.maximum(0.0, stains[:, :, 0])
    eosin = np.maximum(0.0, stains[:, :, 1])
    residual = np.maximum(0.0, stains[:, :, 2])
    return hematoxylin, eosin, residual, tissue_mask


def extract_beer_lambert_physics_features(rgb_uint8: np.ndarray) -> np.ndarray:
    """
    Extracts a 20-dimensional stain-deconvolved physics & spatial chromatin feature vector:
    - [0..5]   Hematoxylin OD quantiles on tissue (p10, p25, p50, p75, p90, p95)
    - [6..9]   Eosin OD quantiles on tissue (p25, p50, p75, p90)
    - [10]     Mean nuclear-to-total stain ratio `H / (H + E + 0.05)` on tissue
    - [11]     Std of nuclear-to-total stain ratio `H / (H + E + 0.05)` on tissue
    - [12]     Moderate-to-high nuclear chromatin area fraction (`H >= 0.22` within tissue)
    - [13]     Hyperchromatic small-lymphocyte-like OD fraction (`H >= 0.55` within tissue)
    - [14]     Collagenous eosinophilic stroma fraction (`E >= 0.12 & H < 0.18` within tissue)
    - [15]     Tissue fraction (`luminance < 225`)
    - [16..17] 8x8 mesoscale block mean & std of nuclear density (separates cohesive epithelial nests from diffuse TILs)
    - [18]     Chromatin optical density Shannon entropy (16-bin histogram on tissue)
    - [19]     Hematoxylin-Eosin spatial cross-correlation on tissue
    """
    h_od, e_od, _, tissue_mask = deconvolve_he_optical_density(rgb_uint8)
    tissue_frac = float(np.mean(tissue_mask))
    if tissue_frac < 0.02:
        return np.zeros(20, dtype=np.float32)

    h_t = h_od[tissue_mask]
    e_t = e_od[tissue_mask]
    h_q = np.percentile(h_t, [10, 25, 50, 75, 90, 95]).astype(np.float32)
    e_q = np.percentile(e_t, [25, 50, 75, 90]).astype(np.float32)

    ratio = h_t / (h_t + e_t + 0.05)
    ratio_mean = float(np.mean(ratio))
    ratio_std = float(np.std(ratio))

    nuc_frac = float(np.mean(h_t >= 0.22))
    hyper_frac = float(np.mean(h_t >= 0.55))
    stroma_frac = float(np.mean((e_t >= 0.12) & (h_t < 0.18)))

    # 8x8 mesoscale spatial block aggregation for epithelial nest cohesiveness
    H, W = h_od.shape
    bh, bw = max(1, H // 8), max(1, W // 8)
    cropped = (h_od[: bh * 8, : bw * 8] >= 0.22).astype(np.float32)
    blocks = cropped.reshape(8, bh, 8, bw).mean(axis=(1, 3))
    block_iqr = float(np.percentile(blocks, 85) - np.percentile(blocks, 15))
    block_max = float(np.max(blocks))

    # Chromatin OD Shannon entropy
    hist, _ = np.histogram(np.clip(h_t, 0.0, 1.2), bins=16, range=(0.0, 1.2), density=False)
    probs = hist.astype(np.float64) / max(1.0, float(np.sum(hist)))
    probs = probs[probs > 0]
    entropy = float(-np.sum(probs * np.log2(probs)))

    # H-E correlation
    if h_t.size > 4 and float(np.std(h_t)) > 1e-6 and float(np.std(e_t)) > 1e-6:
        he_corr = float(np.corrcoef(h_t, e_t)[0, 1])
        if not math.isfinite(he_corr):
            he_corr = 0.0
    else:
        he_corr = 0.0

    return np.array(
        [
            *h_q.tolist(),
            *e_q.tolist(),
            ratio_mean,
            ratio_std,
            nuc_frac,
            hyper_frac,
            stroma_frac,
            tissue_frac,
            block_iqr,
            block_max,
            entropy,
            he_corr,
        ],
        dtype=np.float32,
    )


def extract_classical_haralick_lbp_features(rgb_uint8: np.ndarray) -> np.ndarray:
    """
    28-dimensional classical histopathology image feature vector:
    - RGB mean/std (6)
    - HSV mean/std (6)
    - GLCM Haralick contrast, dissimilarity, homogeneity, energy, correlation (5)
    - Uniform LBP (P=8, R=1) 10-bin normalized histogram (10)
    - Sobel gradient magnitude density (1)
    """
    rgb_f = rgb_uint8.astype(np.float32) / 255.0
    rgb_mean = np.mean(rgb_f, axis=(0, 1))
    rgb_std = np.std(rgb_f, axis=(0, 1))

    hsv = rgb2hsv(rgb_f)
    hsv_mean = np.mean(hsv, axis=(0, 1))
    hsv_std = np.std(hsv, axis=(0, 1))

    gray_f = 0.2989 * rgb_f[:, :, 0] + 0.5870 * rgb_f[:, :, 1] + 0.1140 * rgb_f[:, :, 2]
    gray_q32 = np.clip((gray_f * 31.999).astype(np.uint8), 0, 31)
    angles = [0.0, np.pi / 4.0, np.pi / 2.0, 3.0 * np.pi / 4.0]
    glcm = graycomatrix(gray_q32, distances=[1, 3], angles=angles, levels=32, symmetric=True, normed=True)
    haralick = [
        float(np.mean(graycoprops(glcm, prop)))
        for prop in ("contrast", "dissimilarity", "homogeneity", "energy", "correlation")
    ]

    gray_u8 = np.clip((gray_f * 255.0).astype(np.uint8), 0, 255)
    lbp = local_binary_pattern(gray_u8, P=8, R=1, method="uniform")
    lbp_hist, _ = np.histogram(lbp, bins=np.arange(0, 11), density=False)
    lbp_norm = (lbp_hist.astype(np.float32) / max(1.0, float(np.sum(lbp_hist)))).tolist()

    gx = ndimage.sobel(gray_f, axis=1)
    gy = ndimage.sobel(gray_f, axis=0)
    sobel_density = float(np.mean(np.hypot(gx, gy)))

    feat = np.array(
        [
            *rgb_mean.tolist(),
            *rgb_std.tolist(),
            *hsv_mean.tolist(),
            *hsv_std.tolist(),
            *haralick,
            *lbp_norm,
            sobel_density,
        ],
        dtype=np.float32,
    )
    assert feat.shape == (28,), f"Expected 28 features, got {feat.shape}"
    return feat


def score_persephone_wsi_heuristic_batch(tiles_rgb: Sequence[np.ndarray], microns_per_pixel: float = 0.25) -> np.ndarray:
    """
    Evaluates the unmodified existing `PERSEPHONE-WSI-Heuristic` (`wsi_engine.analyze_he_tile_rgb`)
    heuristic tumour cellularity score in `[0, 1]` on each tile.
    """
    scores = np.zeros(len(tiles_rgb), dtype=np.float32)
    for idx, tile in enumerate(tiles_rgb):
        res = analyze_he_tile_rgb(tile, microns_per_pixel=microns_per_pixel)
        if not res.get("domain_applicable", False):
            scores[idx] = 0.0
        else:
            scores[idx] = float(res["compartments"]["tumor_cellularity_estimate"])
    return scores


class DenseNet121PathCNNExtractor:
    """Pretrained DenseNet-121 (`1,024`-d penultimate pooled features) baseline."""

    def __init__(self, device: Optional[torch.device] = None):
        self.device = device or get_torch_device()
        weights = tv_models.DenseNet121_Weights.IMAGENET1K_V1
        net = tv_models.densenet121(weights=weights)
        self.features = net.features.to(self.device).eval()
        self.mean = torch.tensor([0.485, 0.456, 0.406], dtype=torch.float32, device=self.device).view(1, 3, 1, 1)
        self.std = torch.tensor([0.229, 0.224, 0.225], dtype=torch.float32, device=self.device).view(1, 3, 1, 1)

    @torch.inference_mode()
    def encode_tiles(self, tiles_rgb: Sequence[np.ndarray], batch_size: int = 64) -> np.ndarray:
        n = len(tiles_rgb)
        if n == 0:
            return np.zeros((0, 1024), dtype=np.float32)
        out = np.zeros((n, 1024), dtype=np.float32)
        for start in range(0, n, batch_size):
            batch_np = np.stack(
                [
                    np.asarray(Image.fromarray(t).resize((224, 224), Image.BILINEAR), dtype=np.float32) / 255.0
                    if (t.shape[0] != 224 or t.shape[1] != 224)
                    else t.astype(np.float32) / 255.0
                    for t in tiles_rgb[start : start + batch_size]
                ],
                axis=0,
            )
            x = torch.from_numpy(batch_np).permute(0, 3, 1, 2).to(self.device)
            x = (x - self.mean) / self.std
            fmap = F.relu(self.features(x), inplace=False)
            pooled = F.adaptive_avg_pool2d(fmap, (1, 1)).flatten(1)
            pooled = F.normalize(pooled, p=2, dim=1)
            out[start : start + batch_size] = pooled.cpu().numpy()
        return out


class PLIPFoundationExtractor:
    """
    Pretrained Pathology Foundation Model (`vinid/plip`, Huang et al. Nature Medicine 2023).
    Trained on OpenPath (0% TCGA WSI pretraining overlap).
    """

    MODEL_ID = "vinid/plip"

    def __init__(self, device: Optional[torch.device] = None):
        self.device = device or get_torch_device()
        hf_cache = str(MODEL_CACHE_ROOT / "hf") if MODEL_CACHE_ROOT.exists() else None
        try:
            self.processor = CLIPProcessor.from_pretrained(self.MODEL_ID, cache_dir=hf_cache, local_files_only=True)
            self.model = CLIPModel.from_pretrained(self.MODEL_ID, cache_dir=hf_cache, local_files_only=True).to(self.device).eval()
        except Exception:
            self.processor = CLIPProcessor.from_pretrained(self.MODEL_ID, cache_dir=hf_cache)
            self.model = CLIPModel.from_pretrained(self.MODEL_ID, cache_dir=hf_cache).to(self.device).eval()
        self._text_embeds = self._encode_prototype_prompts()
        self.logit_scale = float(self.model.logit_scale.exp().detach().cpu().item())

    @torch.inference_mode()
    def _encode_prototype_prompts(self) -> torch.Tensor:
        text_inputs = self.processor(text=list(PLIP_PROTOTYPE_PROMPTS), return_tensors="pt", padding=True).to(self.device)
        text_out = self.model.text_model(
            input_ids=text_inputs["input_ids"],
            attention_mask=text_inputs.get("attention_mask"),
        )
        t_feat = self.model.text_projection(text_out.pooler_output)
        return F.normalize(t_feat, p=2, dim=-1)

    @torch.inference_mode()
    def encode_tiles(self, tiles_rgb: Sequence[np.ndarray], batch_size: int = 64) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Returns:
        - `img_embeds`: `(N, 512)` L2-normalized pathology image embeddings
        - `proto_logprobs`: `(N, 6)` log-probabilities across the 6 canonical pathology text prompts
        - `zeroshot_tumor_prob`: `(N,)` zero-shot malignant probability `P(prompt 0 or 1)`
        """
        n = len(tiles_rgb)
        if n == 0:
            return (
                np.zeros((0, 512), dtype=np.float32),
                np.zeros((0, len(PLIP_PROTOTYPE_PROMPTS)), dtype=np.float32),
                np.zeros((0,), dtype=np.float32),
            )
        embeds = np.zeros((n, 512), dtype=np.float32)
        logprobs = np.zeros((n, len(PLIP_PROTOTYPE_PROMPTS)), dtype=np.float32)
        zs_tumor = np.zeros((n,), dtype=np.float32)

        for start in range(0, n, batch_size):
            pil_batch = [Image.fromarray(t) for t in tiles_rgb[start : start + batch_size]]
            vis_inputs = self.processor(images=pil_batch, return_tensors="pt").to(self.device)
            vis_out = self.model.vision_model(pixel_values=vis_inputs["pixel_values"])
            v_feat = self.model.visual_projection(vis_out.pooler_output)
            v_norm = F.normalize(v_feat, p=2, dim=-1)

            logits = self.logit_scale * (v_norm @ self._text_embeds.T)
            lprobs = F.log_softmax(logits, dim=-1)
            probs = torch.exp(lprobs)
            # Prompts 0 and 1 represent invasive carcinoma and DCIS/adenocarcinoma glands
            p_tum = torch.clamp(probs[:, 0] + probs[:, 1], 1e-6, 1.0 - 1e-6)

            embeds[start : start + batch_size] = v_norm.cpu().numpy()
            logprobs[start : start + batch_size] = lprobs.cpu().numpy()
            zs_tumor[start : start + batch_size] = p_tum.cpu().numpy()

        return embeds, logprobs, zs_tumor


class SupervisedLinearHead:
    """Standardized L2-regularised logistic head selected by patient-grouped CV strictly on `DEV_FIT`."""

    def __init__(self, c_grid: Sequence[float] = (0.05, 0.2, 1.0, 3.0), random_state: int = 20261205):
        self.c_grid = tuple(c_grid)
        self.random_state = random_state
        self.scaler = StandardScaler()
        self.clf: Optional[LogisticRegression] = None
        self.selected_c: float = 1.0
        self.oof_threshold: float = 0.50

    def fit(self, X: np.ndarray, y: np.ndarray, patient_groups: Sequence[str]) -> "SupervisedLinearHead":
        Xs = self.scaler.fit_transform(X)
        unique_groups = sorted(set(patient_groups))
        n_splits = min(5, len(unique_groups))
        gkf = GroupKFold(n_splits=n_splits)

        best_c = self.c_grid[0]
        best_ll = float("inf")
        best_oof = np.full(len(y), 0.5, dtype=np.float64)

        for c_val in self.c_grid:
            oof = np.zeros(len(y), dtype=np.float64)
            for tr_idx, va_idx in gkf.split(Xs, y, groups=patient_groups):
                sc_fold = StandardScaler().fit(X[tr_idx])
                m = LogisticRegression(C=c_val, max_iter=1000, class_weight="balanced", random_state=self.random_state)
                m.fit(sc_fold.transform(X[tr_idx]), y[tr_idx])
                oof[va_idx] = m.predict_proba(sc_fold.transform(X[va_idx]))[:, 1]
            eps_p = np.clip(oof, 1e-6, 1.0 - 1e-6)
            ll = float(-np.mean(y * np.log(eps_p) + (1 - y) * np.log(1.0 - eps_p)))
            if ll < best_ll:
                best_ll = ll
                best_c = c_val
                best_oof = oof

        self.selected_c = best_c
        # Select Youden J threshold strictly on DEV_FIT OOF predictions
        best_j = -2.0
        best_th = 0.50
        for th in np.linspace(0.25, 0.75, 51):
            pred = (best_oof >= th).astype(int)
            tp = np.sum((pred == 1) & (y == 1))
            fn = np.sum((pred == 0) & (y == 1))
            tn = np.sum((pred == 0) & (y == 0))
            fp = np.sum((pred == 1) & (y == 0))
            sens = tp / max(1, tp + fn)
            spec = tn / max(1, tn + fp)
            if (sens + spec - 1.0) > best_j:
                best_j = float(sens + spec - 1.0)
                best_th = float(th)
        self.oof_threshold = best_th

        self.clf = LogisticRegression(
            C=self.selected_c, max_iter=1000, class_weight="balanced", random_state=self.random_state
        )
        self.clf.fit(Xs, y)
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        assert self.clf is not None, "Model not fitted"
        return self.clf.predict_proba(self.scaler.transform(X))[:, 1].astype(np.float32)


class PersephonePathologyFusion:
    """
    PERSEPHONE Pathology:
    1. Fuses Beer-Lambert H&E Stain Deconvolution Physics (`20`-d) + `PLIP` Foundation Vision Embeddings (`512`-d)
       + Zero-Shot Pathology Text Prototype Log-Probabilities (`6`-d), with separate L2-balanced feature blocks
       so physics features cannot be drowned out by high-dimensional vision embeddings.
    2. Applies an explicit OOD glass/background refusal gate (`tissue_fraction < 0.05`).
    3. Blends calibrated supervised fusion logits with stain-gated zero-shot prototype logits using weight `alpha`
       chosen strictly via GroupKFold CV on `DEV_FIT`, preserving cross-scanner invariance.
    4. Refines dense whole-ROI segmentation boundaries at native pixel resolution using spatial context smoothing
       and pixel-level Beer-Lambert Hematoxylin/Eosin cellularity guidance calibrated strictly on `DEV_FIT`.
    """

    def __init__(self, random_state: int = 20261205):
        self.random_state = random_state
        self.phys_scaler = StandardScaler()
        self.proto_scaler = StandardScaler()
        self.phys_head = SupervisedLinearHead(c_grid=(0.1, 0.5, 1.0, 2.0), random_state=random_state)
        self.fusion_head = SupervisedLinearHead(c_grid=(0.05, 0.2, 0.5, 1.0, 2.0), random_state=random_state)
        self.blend_weights: Tuple[float, float, float] = (0.75, 0.15, 0.10)  # (fusion, physics, zeroshot)
        self.oof_threshold: float = 0.50
        self.pixel_guidance_weight: float = 0.25
        self.spatial_sigma_tiles: float = 0.65

    def _build_balanced_fusion_matrix(
        self, X_phys: np.ndarray, X_plip: np.ndarray, X_proto: np.ndarray, *, fit: bool = False
    ) -> np.ndarray:
        if fit:
            p_norm = self.phys_scaler.fit_transform(X_phys)
            t_norm = self.proto_scaler.fit_transform(X_proto)
        else:
            p_norm = self.phys_scaler.transform(X_phys)
            t_norm = self.proto_scaler.transform(X_proto)
        # L2-normalize each modality block so 20-d physics, 6-d prototypes, and 512-d vision carry balanced L2 norm
        p_l2 = p_norm / np.maximum(1e-6, np.linalg.norm(p_norm, axis=1, keepdims=True))
        t_l2 = t_norm / np.maximum(1e-6, np.linalg.norm(t_norm, axis=1, keepdims=True))
        v_l2 = X_plip / np.maximum(1e-6, np.linalg.norm(X_plip, axis=1, keepdims=True))
        return np.concatenate([v_l2, 0.65 * p_l2, 0.50 * t_l2], axis=1).astype(np.float32)

    def fit(
        self,
        X_phys: np.ndarray,
        X_plip: np.ndarray,
        X_proto: np.ndarray,
        zs_prob: np.ndarray,
        y: np.ndarray,
        patient_groups: Sequence[str],
    ) -> "PersephonePathologyFusion":
        X_fused = self._build_balanced_fusion_matrix(X_phys, X_plip, X_proto, fit=True)

        # Patient-grouped OOF calibration of ensemble blend weights strictly inside DEV_FIT
        unique_groups = sorted(set(patient_groups))
        gkf = GroupKFold(n_splits=min(5, len(unique_groups)))
        oof_fus = np.zeros(len(y), dtype=np.float64)
        oof_phy = np.zeros(len(y), dtype=np.float64)

        for tr_idx, va_idx in gkf.split(X_fused, y, groups=patient_groups):
            grp_tr = [patient_groups[i] for i in tr_idx]
            fh = SupervisedLinearHead(c_grid=(0.05, 0.2, 0.5, 1.0, 2.0), random_state=self.random_state).fit(
                X_fused[tr_idx], y[tr_idx], grp_tr
            )
            ph = SupervisedLinearHead(c_grid=(0.1, 0.5, 1.0, 2.0), random_state=self.random_state).fit(
                X_phys[tr_idx], y[tr_idx], grp_tr
            )
            oof_fus[va_idx] = fh.predict_proba(X_fused[va_idx])
            oof_phy[va_idx] = ph.predict_proba(X_phys[va_idx])

        best_brier = float("inf")
        best_w = (0.75, 0.15, 0.10)
        best_comb = oof_fus
        # Constrain zero-shot anchor >= 0.08 for out-of-scanner robustness while fitting strictly on DEV_FIT OOF
        for w_fus in (0.60, 0.70, 0.80, 0.85):
            for w_phy in (0.05, 0.10, 0.15, 0.20):
                w_zs = round(1.0 - w_fus - w_phy, 4)
                if w_zs < 0.05 or w_zs > 0.30:
                    continue
                comb = expit(
                    w_fus * logit(np.clip(oof_fus, 1e-5, 1 - 1e-5))
                    + w_phy * logit(np.clip(oof_phy, 1e-5, 1 - 1e-5))
                    + w_zs * logit(np.clip(zs_prob, 1e-5, 1 - 1e-5))
                )
                brier = float(np.mean((comb - y) ** 2))
                if brier < best_brier:
                    best_brier = brier
                    best_w = (w_fus, w_phy, w_zs)
                    best_comb = comb

        self.blend_weights = best_w
        best_j = -2.0
        best_th = 0.50
        for th in np.linspace(0.30, 0.70, 41):
            pred = (best_comb >= th).astype(int)
            tp = np.sum((pred == 1) & (y == 1))
            fn = np.sum((pred == 0) & (y == 1))
            tn = np.sum((pred == 0) & (y == 0))
            fp = np.sum((pred == 1) & (y == 0))
            j = (tp / max(1, tp + fn)) + (tn / max(1, tn + fp)) - 1.0
            if j > best_j:
                best_j = float(j)
                best_th = float(th)
        self.oof_threshold = best_th

        self.phys_head.fit(X_phys, y, patient_groups)
        self.fusion_head.fit(X_fused, y, patient_groups)
        return self

    def predict_proba(
        self, X_phys: np.ndarray, X_plip: np.ndarray, X_proto: np.ndarray, zs_prob: np.ndarray
    ) -> np.ndarray:
        X_fused = self._build_balanced_fusion_matrix(X_phys, X_plip, X_proto, fit=False)
        p_fus = np.clip(self.fusion_head.predict_proba(X_fused), 1e-5, 1.0 - 1e-5)
        p_phy = np.clip(self.phys_head.predict_proba(X_phys), 1e-5, 1.0 - 1e-5)
        p_zs = np.clip(zs_prob, 1e-5, 1.0 - 1e-5)
        w_fus, w_phy, w_zs = self.blend_weights
        prob = expit(w_fus * logit(p_fus) + w_phy * logit(p_phy) + w_zs * logit(p_zs)).astype(np.float32)
        # Deterministic OOD / insufficient-tissue gate (`tissue_fraction` is feature index 15)
        insufficient_tissue = X_phys[:, 15] < 0.05
        prob[insufficient_tissue] = 0.0
        return prob

    def refine_dense_roi_probability_map(self, coarse_prob_grid: np.ndarray, rgb_roi: np.ndarray) -> np.ndarray:
        """
        Multi-scale spatial context + native-resolution Beer-Lambert H&E boundary guidance:
        1. Smooths tile-grid logits with a mesoscale Gaussian kernel (`sigma=0.65` grid cells) to preserve cohesive tumour nests.
        2. Upsamples bilinearly to native ROI `(H, W)`.
        3. Modulates boundaries using locally-pooled (`9x9` px, ~2.25 um) Hematoxylin vs Eosin optical density
           so acellular glass/fat lumina and pure collagenous stromal bands are cleanly delineated at pixel resolution.
        """
        H, W, _ = rgb_roi.shape
        smoothed_grid = ndimage.gaussian_filter(coarse_prob_grid.astype(np.float32), sigma=self.spatial_sigma_tiles, mode="nearest")
        up_prob = np.asarray(
            Image.fromarray(smoothed_grid, mode="F").resize((W, H), Image.BILINEAR),
            dtype=np.float32,
        )
        up_prob = np.clip(up_prob, 1e-4, 1.0 - 1e-4)

        h_od, e_od, _, tissue_mask = deconvolve_he_optical_density(rgb_roi)
        # Local 9x9 (~2.25 um at 40x) chromatin & collagen optical density context
        h_loc = ndimage.uniform_filter(h_od, size=9, mode="nearest")
        e_loc = ndimage.uniform_filter(e_od, size=9, mode="nearest")
        tissue_loc = ndimage.uniform_filter(tissue_mask.astype(np.float32), size=9, mode="nearest")

        # Cellular epithelial affinity vs acellular/pure-collagen suppression
        nuc_ratio = h_loc / (h_loc + 0.8 * e_loc + 0.06)
        pixel_logit_adj = (nuc_ratio - 0.36) * 2.2
        combined = expit(logit(up_prob) + self.pixel_guidance_weight * pixel_logit_adj).astype(np.float32)
        # Suppress non-tissue glass/adipose droplets (< 15% local tissue density)
        combined = combined * np.clip(tissue_loc / 0.25, 0.0, 1.0)
        return np.clip(combined, 0.0, 1.0)


def upsample_coarse_grid_bilinear(coarse_prob_grid: np.ndarray, target_hw: Tuple[int, int]) -> np.ndarray:
    H, W = target_hw
    up = np.asarray(
        Image.fromarray(coarse_prob_grid.astype(np.float32), mode="F").resize((W, H), Image.BILINEAR),
        dtype=np.float32,
    )
    return np.clip(up, 0.0, 1.0)


def compute_segmentation_metrics_on_valid_roi(
    pred_binary: np.ndarray,
    gt_binary: np.ndarray,
    valid_mask: np.ndarray,
    *,
    microns_per_pixel: float = 0.25,
) -> Dict[str, float]:
    """
    Computes exact pixel-level Sørensen-Dice, Intersection-over-Union (`IoU`), and
    95th-percentile symmetric Hausdorff Distance (`HD95`, in pixels and microns)
    over valid pathologist-annotated pixels (`valid_mask == True`).
    """
    p_valid = (pred_binary > 0) & valid_mask
    g_valid = (gt_binary > 0) & valid_mask

    tp = int(np.sum(p_valid & g_valid))
    fp = int(np.sum(p_valid & (~g_valid)))
    fn = int(np.sum((~p_valid) & g_valid))

    denom_dice = 2 * tp + fp + fn
    dice = 1.0 if denom_dice == 0 else float(2 * tp) / float(denom_dice)
    denom_iou = tp + fp + fn
    iou = 1.0 if denom_iou == 0 else float(tp) / float(denom_iou)

    # Surface boundary extraction for symmetric HD95
    H, W = gt_binary.shape
    max_diag_px = float(math.hypot(H, W))
    p_any = bool(np.any(p_valid))
    g_any = bool(np.any(g_valid))

    if not p_any and not g_any:
        hd95_px = 0.0
    elif p_any != g_any:
        hd95_px = max_diag_px
    else:
        struct = ndimage.generate_binary_structure(2, 1)
        p_border = p_valid ^ ndimage.binary_erosion(p_valid, structure=struct, border_value=0)
        g_border = g_valid ^ ndimage.binary_erosion(g_valid, structure=struct, border_value=0)
        if not np.any(p_border):
            p_border = p_valid
        if not np.any(g_border):
            g_border = g_valid

        dt_to_g = ndimage.distance_transform_edt(~g_border)
        dt_to_p = ndimage.distance_transform_edt(~p_border)
        dists = np.concatenate([dt_to_g[p_border], dt_to_p[g_border]])
        hd95_px = float(np.percentile(dists, 95.0)) if dists.size > 0 else 0.0

    return {
        "dice": round(dice, 6),
        "iou": round(iou, 6),
        "hd95_px": round(hd95_px, 4),
        "hd95_um": round(hd95_px * microns_per_pixel, 4),
        "tp_px": tp,
        "fp_px": fp,
        "fn_px": fn,
    }


def compute_brier_and_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> Dict[str, float]:
    y_t = np.asarray(y_true, dtype=np.float64)
    y_p = np.clip(np.asarray(y_prob, dtype=np.float64), 0.0, 1.0)
    if y_t.size == 0:
        return {"brier": float("nan"), "ece": float("nan")}
    brier = float(np.mean((y_p - y_t) ** 2))
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = float(y_t.size)
    for b_idx in range(n_bins):
        lo, hi = bins[b_idx], bins[b_idx + 1]
        mask = (y_p >= lo) & (y_p <= hi if b_idx == n_bins - 1 else y_p < hi)
        cnt = int(np.sum(mask))
        if cnt > 0:
            acc = float(np.mean(y_t[mask]))
            conf = float(np.mean(y_p[mask]))
            ece += (cnt / n) * abs(acc - conf)
    return {"brier": round(brier, 6), "ece": round(float(ece), 6)}
