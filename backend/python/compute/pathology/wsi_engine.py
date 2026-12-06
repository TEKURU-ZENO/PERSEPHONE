"""
PERSEPHONE Digital Pathology & Whole-Slide Tissue Intelligence Engine.

Implements:
1. Ruifrok & Johnston (2001) Beer-Lambert Optical Density H&E Stain Deconvolution
   on RGB histopathology images/tiles (`Hematoxylin`, `Eosin`, `Residual`).
2. Tissue-vs-glass background masking and strict Out-of-Distribution (OOD) refusal
   for blank, non-stained grayscale, or corrupted non-histology images.
3. Quantitative compartment segmentation (`tumor_cellularity_estimate`, `stromal_fraction`,
   `necrosis_or_acellular_fraction`, `til_lymphocyte_density_per_mm2`) and nuclear morphometry.
4. Direct lookup against the real Human Protein Atlas v25 Immunohistochemistry (IHC)
   reference (`data/tumor_intelligence/genomics/hpa_v25_normal_ihc.zip`) when available.
"""
from __future__ import annotations

import csv
from functools import lru_cache
import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
import numpy as np
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[4]
HPA_IHC_ZIP = ROOT / "data" / "tumor_intelligence" / "genomics" / "hpa_v25_normal_ihc.zip"
HPA_IHC_EXTRACT_JSON = ROOT / "datasets" / "reference" / "hpa_v25_oncology_ihc_extract.json"

# Ruifrok & Johnston (Anal Quant Cytol Histol 2001) normalized H&E optical density matrix
_HE_MATRIX = np.array([
    [0.650, 0.704, 0.286],   # Hematoxylin (nuclei)
    [0.072, 0.990, 0.105],   # Eosin (stroma / cytoplasm)
    [0.268, 0.570, 0.776],   # Residual / DAB orthogonal axis
], dtype=np.float64)
_HE_INV = np.linalg.inv(_HE_MATRIX)


def analyze_he_tile_rgb(
    rgb_array: np.ndarray,
    *,
    microns_per_pixel: float = 0.50,
    slide_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Analyzes an RGB H&E histopathology tile `(H, W, 3)` (`uint8` in `[0, 255]`),
    enforcing domain-applicability gates before quantifying nuclear/stromal/immune compartments.
    """
    arr = np.asarray(rgb_array)
    if arr.ndim != 3 or arr.shape[2] != 3 or arr.shape[0] < 16 or arr.shape[1] < 16:
        raise ValueError("Pathology tile must be an RGB image array `(H, W, 3)` with H, W >= 16.")
    if microns_per_pixel <= 0:
        raise ValueError("microns_per_pixel must be positive.")

    rgb = np.clip(arr.astype(np.float64), 1.0, 255.0)
    tile_sha = hashlib.sha256(arr.astype(np.uint8).tobytes()).hexdigest()

    # 1. Domain Applicability / OOD Gate
    luminance = np.mean(rgb, axis=2)
    tissue_mask = luminance < 225.0  # Bright white glass background has R,G,B > 225
    tissue_fraction = float(np.mean(tissue_mask))
    if tissue_fraction < 0.05:
        return {
            "status": "REFUSED_INSUFFICIENT_TISSUE",
            "domain_applicable": False,
            "reason": f"Glass/background occupies {1.0 - tissue_fraction:.1%} of tile (< 5% tissue present).",
            "tile_sha256": tile_sha,
        }

    # Check chromaticity: grayscale / unstained radiographs have near-identical R, G, B channels
    rg_diff = float(np.mean(np.abs(rgb[tissue_mask, 0] - rgb[tissue_mask, 1])))
    rb_diff = float(np.mean(np.abs(rgb[tissue_mask, 0] - rgb[tissue_mask, 2])))
    if max(rg_diff, rb_diff) < 4.0:
        return {
            "status": "REFUSED_OUT_OF_DOMAIN_NON_STAINED",
            "domain_applicable": False,
            "reason": "Input image lacks H&E chromatic absorption (appears unstained/grayscale); pathology segmentation refused.",
            "tile_sha256": tile_sha,
        }

    # 2. Beer-Lambert Optical Density & Stain Deconvolution
    od = -np.log10(rgb / 255.0)
    stains = np.tensordot(od, _HE_INV.T, axes=([2], [0]))
    hematoxylin = np.maximum(0.0, stains[:, :, 0])
    eosin = np.maximum(0.0, stains[:, :, 1])

    # 3. Nuclear segmentation on Hematoxylin OD channel
    h_vals = hematoxylin[tissue_mask]
    h_thresh = max(0.18, float(np.percentile(h_vals, 72.0)))
    nuclear_mask = (hematoxylin >= h_thresh) & tissue_mask
    nuclear_mask = ndimage.binary_opening(nuclear_mask, structure=np.ones((2, 2), dtype=bool))

    stroma_mask = tissue_mask & (~nuclear_mask) & (eosin >= 0.08)
    necrosis_or_edema_mask = tissue_mask & (~nuclear_mask) & (~stroma_mask)

    # 4. Connected-component nuclear morphometry (distinguish small hyperchromatic TILs from larger epithelial/tumour nuclei)
    labeled_nuc, n_nuclei = ndimage.label(nuclear_mask)
    px_area_um2 = float(microns_per_pixel ** 2)
    tile_area_mm2 = float(arr.shape[0] * arr.shape[1] * px_area_um2) / 1e6
    tissue_area_mm2 = max(1e-6, tile_area_mm2 * tissue_fraction)

    tumor_like_nuclei = 0
    til_like_nuclei = 0
    nuclear_areas_um2: List[float] = []

    if n_nuclei > 0:
        comp_sizes = np.bincount(labeled_nuc.ravel())[1:]
        mean_h_by_comp = ndimage.mean(hematoxylin, labels=labeled_nuc, index=np.arange(1, n_nuclei + 1))
        for px_count, mean_h in zip(comp_sizes, mean_h_by_comp):
            area_um2 = float(px_count) * px_area_um2
            if area_um2 < 6.0:
                continue  # Sub-nuclear debris
            nuclear_areas_um2.append(area_um2)
            # Small dense round lymphocytes (~12-42 um^2 with high Hematoxylin optical density)
            if 10.0 <= area_um2 <= 42.0 and float(mean_h) >= h_thresh * 1.15:
                til_like_nuclei += 1
            elif area_um2 > 42.0 or float(mean_h) < h_thresh * 1.15:
                tumor_like_nuclei += 1

    total_classified_nuclei = tumor_like_nuclei + til_like_nuclei
    nuclear_tissue_ratio = float(np.sum(nuclear_mask)) / max(1, int(np.sum(tissue_mask)))
    epithelial_prop = (tumor_like_nuclei / total_classified_nuclei) if total_classified_nuclei > 0 else 0.0
    cellularity_est = min(0.98, round(nuclear_tissue_ratio * 1.8 * max(0.3, epithelial_prop), 4))
    stromal_frac = round(float(np.sum(stroma_mask)) / max(1, int(np.sum(tissue_mask))), 4)
    necrosis_frac = round(float(np.sum(necrosis_or_edema_mask)) / max(1, int(np.sum(tissue_mask))), 4)
    til_density_mm2 = round(til_like_nuclei / tissue_area_mm2, 2)

    return {
        "status": "ANALYZED",
        "domain_applicable": True,
        "slide_id": slide_id,
        "tile_sha256": tile_sha,
        "tissue_fraction": round(tissue_fraction, 4),
        "compartments": {
            "tumor_cellularity_estimate": cellularity_est,
            "stromal_fraction": stromal_frac,
            "necrosis_or_acellular_fraction": necrosis_frac,
            "nuclear_area_fraction": round(nuclear_tissue_ratio, 4),
        },
        "immune_spatial": {
            "til_lymphocyte_count": til_like_nuclei,
            "tumor_epithelial_nuclei_count": tumor_like_nuclei,
            "til_density_per_mm2": til_density_mm2,
        },
        "nuclear_morphometry": {
            "Segmented_nuclei_count": len(nuclear_areas_um2),
            "mean_nuclear_area_um2": round(float(np.mean(nuclear_areas_um2)), 2) if nuclear_areas_um2 else None,
            "std_nuclear_area_um2": round(float(np.std(nuclear_areas_um2)), 2) if nuclear_areas_um2 else None,
        },
        "epistemic_class": "MODEL_DERIVED_ESTIMATE",
        "method": "Ruifrok-Johnston Beer-Lambert H&E optical density deconvolution",
    }


@lru_cache(maxsize=64)
def lookup_hpa_normal_ihc(gene_symbol: str) -> List[Dict[str, str]]:
    """Reads verified Human Protein Atlas v25 Immunohistochemistry calls for `gene_symbol`."""
    sym = str(gene_symbol or "").strip().upper()
    if not sym:
        return []
    if not HPA_IHC_ZIP.is_file():
        if HPA_IHC_EXTRACT_JSON.is_file():
            doc = json.loads(HPA_IHC_EXTRACT_JSON.read_text(encoding="utf-8"))
            return list((doc.get("genes") or {}).get(sym, []))
        return []
    matches: List[Dict[str, str]] = []
    with zipfile.ZipFile(HPA_IHC_ZIP, "r") as zf:
        tsv_name = zf.namelist()[0]
        with zf.open(tsv_name, "r") as raw_fp:
            text_fp = io.TextIOWrapper(raw_fp, encoding="utf-8", errors="replace")
            reader = csv.DictReader(text_fp, delimiter="\t")
            for row in reader:
                gname = (row.get("Gene name") or "").strip().upper()
                if gname == sym:
                    matches.append({
                        "gene": gname,
                        "tissue": str(row.get("Tissue") or ""),
                        "cell_type": str(row.get("Cell type") or ""),
                        "level": str(row.get("Level") or ""),
                        "reliability": str(row.get("Reliability") or ""),
                    })
                    if len(matches) >= 25:
                        break
    return matches


class PathologyRegistry:
    """Entrypoint for H&E tile compartment analysis and HPA v25 IHC reference lookup."""

    @staticmethod
    def analyze_slide_tile(payload: Dict[str, Any]) -> Dict[str, Any]:
        rgb = payload.get("rgb_tile")
        if rgb is None:
            raise ValueError("Pathology tile analysis requires `rgb_tile` (`(H, W, 3)` uint8 array).")
        mpp = float(payload.get("microns_per_pixel", 0.50))
        res = analyze_he_tile_rgb(np.asarray(rgb, dtype=np.uint8), microns_per_pixel=mpp, slide_id=payload.get("slide_id"))
        gene = payload.get("ihc_gene")
        if gene:
            res["hpa_v25_normal_ihc"] = lookup_hpa_normal_ihc(str(gene))
        return res
