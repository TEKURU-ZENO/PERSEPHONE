#!/usr/bin/env python3
"""Prefetches MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli into workspace git-ignored cache."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = ROOT / "data" / "trial_benchmarks" / "model_cache" / "hf"
os.environ["HF_HOME"] = str(CACHE_DIR)

from transformers import AutoModelForSequenceClassification, AutoTokenizer

MODEL_NAME = "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli"
MODEL_REVISION = "6f5cf0a2b59cabb106aca4c287eed12e357e90eb"


def main() -> int:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Prefetching {MODEL_NAME}@{MODEL_REVISION[:12]} into {CACHE_DIR}...")
    _ = AutoTokenizer.from_pretrained(MODEL_NAME, revision=MODEL_REVISION, cache_dir=str(CACHE_DIR))
    _ = AutoModelForSequenceClassification.from_pretrained(
        MODEL_NAME, revision=MODEL_REVISION, cache_dir=str(CACHE_DIR), use_safetensors=True
    )
    print("DeBERTa-v3 NLI weights verified in workspace cache.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
