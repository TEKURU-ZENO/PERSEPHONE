#!/usr/bin/env python3
"""Prefetches DenseNet121 and vinid/plip weights into workspace-local git-ignored cache."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_ROOT = ROOT / "data" / "pathology_benchmarks" / "model_cache"
os.environ["TORCH_HOME"] = str(CACHE_ROOT / "torch")
os.environ["HF_HOME"] = str(CACHE_ROOT / "hf")

import torch
import torchvision.models as tv_models
from transformers import CLIPModel, CLIPProcessor


def main() -> int:
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    torch.hub.set_dir(str(CACHE_ROOT / "torch" / "hub"))
    print(f"Prefetching DenseNet121_Weights.IMAGENET1K_V1 into {CACHE_ROOT}...")
    _ = tv_models.densenet121(weights=tv_models.DenseNet121_Weights.IMAGENET1K_V1)
    print("Prefetching vinid/plip processor and vision-language model...")
    hf_dir = str(CACHE_ROOT / "hf")
    _ = CLIPProcessor.from_pretrained("vinid/plip", cache_dir=hf_dir)
    _ = CLIPModel.from_pretrained("vinid/plip", cache_dir=hf_dir)
    print("All BM-11 pretrained weights verified in workspace cache.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
