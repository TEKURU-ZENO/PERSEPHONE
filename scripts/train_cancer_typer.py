#!/usr/bin/env python3
"""
scripts/train_cancer_typer.py

Trains the cross-cohort cancer typing model and locks it for its one test. The choices it may make are
fixed in research/preregistration/cancer_typing_v2.md, and it never reads a test cohort's expression values.

    python scripts/train_cancer_typer.py
"""

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.tumor_intelligence.cancer_typer import (
    CACHE_DIR,
    PCAWG_EXPRESSION,
    PCAWG_EXPRESSION_URL,
    TYPER_DIR,
    build_training_cache,
    model_genes,
    pcawg_gene_ids,
    train_typer,
)

PREREGISTRATION = ROOT_DIR / "research" / "preregistration" / "cancer_typing_v2.md"


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Train and lock the cancer typing model.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rebuild-cache", action="store_true")
    args = parser.parse_args()

    if not PREREGISTRATION.exists():
        print(f"{PREREGISTRATION} is missing, so there is no fixed design to train against.")
        return 2
    lock = TYPER_DIR / "lock.json"
    if lock.exists():
        print(f"{lock} exists, so this model is locked. Retraining would mean a new test is needed.")
        return 2

    if not PCAWG_EXPRESSION.exists():
        print("Downloading the PCAWG matrix, to read its gene names only", flush=True)
        PCAWG_EXPRESSION.parent.mkdir(parents=True, exist_ok=True)
        partial = PCAWG_EXPRESSION.with_name(PCAWG_EXPRESSION.name + ".part")
        request = urllib.request.Request(PCAWG_EXPRESSION_URL, headers={"User-Agent": "PERSEPHONE-Research/1.0"})
        with urllib.request.urlopen(request, timeout=300) as response, open(partial, "wb") as handle:
            shutil.copyfileobj(response, handle, 1 << 20)
        partial.replace(PCAWG_EXPRESSION)

    if args.rebuild_cache or not (CACHE_DIR / "meta.json").exists():
        genes, mapping = model_genes(pcawg=pcawg_gene_ids())
        print(f"Genes in both pipelines: {len(genes)}", flush=True)
        build_training_cache(genes, mapping, progress=lambda text: print(text, flush=True))

    artifact = train_typer(args.seed, progress=lambda text: print(text, flush=True))
    lock.write_text(json.dumps({
        "preregistration_sha256": file_hash(PREREGISTRATION),
        "model_sha256": file_hash(TYPER_DIR / "typer.joblib"),
        "pcawg_sha256": file_hash(PCAWG_EXPRESSION),
        "locked_at": artifact["trained_at"],
    }, indent=1), encoding="utf-8")
    print(json.dumps({k: artifact[k] for k in ("config", "threshold", "selection_scores", "selection_per_cancer", "training_samples")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
