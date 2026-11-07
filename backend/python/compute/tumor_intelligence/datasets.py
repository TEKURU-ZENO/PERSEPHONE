"""
backend/python/compute/tumor_intelligence/datasets.py

Fetch-on-demand training data. Each dataset is downloaded once into the git-ignored data/ folder
and verified against a pinned SHA-256, so a changed upstream file fails instead of silently
altering results.
"""

from __future__ import annotations

import csv
import hashlib
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[4]
DATA_DIR = ROOT_DIR / "data"


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    url: str
    sha256: str
    relative_path: str
    description: str
    citation: str


WDBC = DatasetSpec(
    name="wdbc",
    url="https://archive.ics.uci.edu/ml/machine-learning-databases/breast-cancer-wisconsin/wdbc.data",
    sha256="d606af411f3e5be8a317a5a8b652b425aaf0ff38ca683d5327ffff94c3695f4a",
    relative_path="tumor_intelligence/wdbc.data",
    description="Breast Cancer Wisconsin (Diagnostic): 569 fine-needle-aspirate breast masses, 30 nuclear features.",
    citation="Street WN, Wolberg WH, Mangasarian OL. Proc SPIE 1993;1905:861-870. UCI ML Repository.",
)

_NUCLEAR_FEATURES = ["radius", "texture", "perimeter", "area", "smoothness", "compactness", "concavity",
                     "concave_points", "symmetry", "fractal_dimension"]
WDBC_FEATURES = [f"{name}_{stat}" for stat in ("mean", "se", "worst") for name in _NUCLEAR_FEATURES]


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ensure_dataset(spec: DatasetSpec, data_dir: Path = DATA_DIR) -> Path:
    """Returns the verified local file, downloading it first if it is absent."""
    target = data_dir / spec.relative_path
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(spec.url, headers={"User-Agent": "PERSEPHONE-Research/1.0"})
        with urllib.request.urlopen(request, timeout=60) as resp:
            payload = resp.read()
        actual = hashlib.sha256(payload).hexdigest()
        if actual != spec.sha256:
            raise ValueError(f"SHA-256 mismatch for {spec.name}: expected {spec.sha256}, got {actual}")
        target.write_bytes(payload)
        return target
    actual = sha256_of(target)
    if actual != spec.sha256:
        raise ValueError(f"SHA-256 mismatch for local {spec.name} at {target}: got {actual}")
    return target


def load_wdbc(data_dir: Path = DATA_DIR) -> Tuple[np.ndarray, np.ndarray]:
    """Returns (features, labels) with label 1 = malignant."""
    path = ensure_dataset(WDBC, data_dir)
    features, labels = [], []
    with open(path, "r", encoding="utf-8") as fp:
        for row in csv.reader(fp):
            if row:
                labels.append(1 if row[1] == "M" else 0)
                features.append([float(v) for v in row[2:]])
    return np.array(features, dtype=float), np.array(labels, dtype=int)


def ensure_ias_dataset(target_dir: Optional[Path] = None) -> Path:
    """Reuses the checksum-verified IAS fetcher."""
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))
    from scripts.fetch_ias_data import fetch_and_extract, get_default_target_dir, verify_extracted_data

    directory = target_dir or get_default_target_dir()
    is_valid, _ = verify_extracted_data(directory)
    if not is_valid:
        fetch_and_extract(directory)
    return directory


def load_ias_relapse_labels(ias_dir: Path) -> Dict[str, Dict[str, bool]]:
    """
    Parses the dataset's own classification file into {cohort: {patient_stem: relapsed}}.
    Patients listed as metastatic are excluded because that is a different outcome.
    """
    labels: Dict[str, Dict[str, bool]] = {}
    cohort: Optional[str] = None
    section: Optional[str] = None
    text = (ias_dir / "classificationsofpatients.txt").read_text(encoding="utf-8", errors="replace")
    for raw in text.splitlines():
        line = raw.strip()
        if line.endswith("_et_al:"):
            cohort = line[:-1]
            labels[cohort] = {}
            continue
        if line.endswith(":"):
            lowered = line.lower()
            if "metastasis" in lowered:
                section = "metastasis"
            elif "without relapse" in lowered:
                section = "no_relapse"
            elif "with relapse" in lowered:
                section = "relapse"
            continue
        if cohort and section in ("no_relapse", "relapse") and line and line[0].isdigit():
            for stem in [t.strip() for t in line.split(",") if t.strip()]:
                labels[cohort][stem] = section == "relapse"
    return labels
