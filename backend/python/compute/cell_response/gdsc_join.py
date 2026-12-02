"""
Joins the public data the CellGemma test needs (research/preregistration/cellgemma.md):

- GDSC2 fitted dose response, release 8.4 (LN_IC50 per drug and cell line; the drug's putative targets)
- GDSC binary genetic features (mutations and copy-number regions per cell line, by COSMIC ID)
- DepMap 24Q4 RSEM expected counts (bulk RNA-seq per cell line, by Sanger model ID via Model.csv)
- Tahoe-100M drug metadata (SMILES, and which drugs CellGemma was fine-tuned on in that screen)

Nothing is imputed: a drug without SMILES, or a cell line without counts or features, is left out and counted.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
DATA = ROOT / "data"
GDSC2 = DATA / "gdsc" / "GDSC2_fitted_dose_response_24Jul22.csv"
COMPOUNDS = DATA / "gdsc" / "screened_compounds_rel_8.4.csv"
MOBEM = DATA / "gdsc" / "mobems" / "GF_PANCAN_nomedia_mobem.csv"
DEPMAP_MODELS = DATA / "depmap_24q4" / "Model.csv"
DEPMAP_PROFILES = DATA / "depmap_24q4" / "OmicsDefaultModelProfiles.csv"
DEPMAP_COUNTS = DATA / "depmap_24q4" / "OmicsExpressionGenesExpectedCountProfile.csv"
TAHOE_DRUGS = DATA / "tahoe" / "drug_metadata.parquet"
HALLMARK = DATA / "reference" / "h.all.v2023.2.Hs.symbols.gmt"
SMILES_CACHE = DATA / "gdsc" / "pubchem_smiles.json"

SHA256 = {
    GDSC2: "9d6dc82b9a072bb00b6139dcd6c4c11de1e047f210382fb726e92ab8dd0eae2a",
    COMPOUNDS: "d3cbb8b595980b36bf92d54af1da1dd995d2e2ce624c7cc70aacf2a754dce782",
    HALLMARK: "8ff1f036f0988c99d42cf9e5ea24d355f10b8ece5e0d4f6edf26a0458f480780",
    TAHOE_DRUGS: "7a04c7a6611e74c92253163b994ff0a47191928ee7511f1c2ca508cee0e79f28",
}
MD5 = {
    DEPMAP_MODELS: "675210d17675f3517b0ce39a3c274f16",
    DEPMAP_PROFILES: "4d342a03701c0a4c0742fedb56c1de40",
    DEPMAP_COUNTS: "0cf3ab585fa9571186a1f5e92bc15ccb",
}
PROLIFERATION_SETS = ("HALLMARK_E2F_TARGETS", "HALLMARK_G2M_CHECKPOINT")


def _digest(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_files() -> Dict[str, str]:
    """Checks every input file against its recorded hash; raises on any mismatch."""
    out = {}
    for path, want in SHA256.items():
        got = _digest(path, "sha256")
        if got != want:
            raise ValueError(f"{path.name}: SHA-256 {got} is not the recorded {want}")
        out[path.name] = got
    for path, want in MD5.items():
        got = _digest(path, "md5")
        if got != want:
            raise ValueError(f"{path.name}: MD5 {got} is not the recorded {want}")
        out[path.name] = got
    return out


def normalise_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def proliferation_genes(path: Path = HALLMARK) -> List[str]:
    genes: Set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if parts[0] in PROLIFERATION_SETS:
            genes.update(g.upper() for g in parts[2:] if g)
    return sorted(genes)


def targets_of(putative_target: str) -> List[str]:
    """GDSC's PUTATIVE_TARGET as gene-like symbols ("PARP1, PARP2" → ["PARP1", "PARP2"])."""
    if not isinstance(putative_target, str):
        return []
    return [t.strip().upper() for t in re.split(r"[,;/]", putative_target) if re.fullmatch(r"[A-Za-z0-9\-]+", t.strip() or "-")]


def load_responses() -> pd.DataFrame:
    """One row per drug and Sanger model: LN_IC50 and the drug's targets. A drug name screened under two IDs keeps
    the ID tested on more cell lines; ties keep the lower ID."""
    g = pd.read_csv(GDSC2)
    sizes = g.groupby(["DRUG_NAME", "DRUG_ID"]).size().reset_index(name="n").sort_values(["DRUG_NAME", "n", "DRUG_ID"], ascending=[True, False, True])
    keep = set(sizes.drop_duplicates("DRUG_NAME")["DRUG_ID"])
    g = g[g.DRUG_ID.isin(keep)]
    return g[["DRUG_ID", "DRUG_NAME", "PUTATIVE_TARGET", "SANGER_MODEL_ID", "COSMIC_ID", "CELL_LINE_NAME", "LN_IC50", "MAX_CONC"]]


def load_features() -> pd.DataFrame:
    """Binary genetic features by COSMIC ID: 270 gene mutations and the copy-number regions (no tissue)."""
    m = pd.read_csv(MOBEM).set_index("COSMIC_ID")
    return m.drop(columns=[c for c in ("TISSUE_FACTOR",) if c in m.columns]).astype(float)


def cna_genes(column: str) -> Tuple[str, List[str]]:
    """'gain.cnaPANCAN1..CCNE1.' → ('gain', ['CCNE1']); regions without named genes give []."""
    kind = column.split(".")[0]
    inside = re.findall(r"\.\.([^.]*)\.", column)
    genes = [x.strip().upper() for part in inside for x in part.split(",") if x.strip()]
    return kind, genes


def depmap_map() -> pd.DataFrame:
    """Sanger model ID → DepMap RNA profile ID."""
    models = pd.read_csv(DEPMAP_MODELS)[["ModelID", "SangerModelID", "CellLineName", "OncotreeLineage"]].dropna(subset=["SangerModelID"])
    profiles = pd.read_csv(DEPMAP_PROFILES)
    rna = profiles[profiles.ProfileType == "rna"][["ModelID", "ProfileID"]]
    return models.merge(rna, on="ModelID", how="inner")


def load_counts(profile_ids: Optional[Set[str]] = None) -> Tuple[pd.DataFrame, List[str]]:
    """Expected counts (profiles × gene symbols), optionally only some profiles. Columns are 'SYMBOL (ENSG…)';
    the symbol is kept, and a symbol on several columns is summed."""
    reader = pd.read_csv(DEPMAP_COUNTS, index_col=0, chunksize=100)
    parts = [chunk if profile_ids is None else chunk[chunk.index.isin(profile_ids)] for chunk in reader]
    counts = pd.concat(parts)
    symbols = [c.split(" (")[0].upper() for c in counts.columns]
    counts.columns = symbols
    counts = counts.T.groupby(level=0).sum().T
    return counts, sorted(set(symbols))


def tahoe_drugs() -> pd.DataFrame:
    d = pd.read_parquet(TAHOE_DRUGS)
    d["key"] = d["drug"].map(normalise_name)
    return d
