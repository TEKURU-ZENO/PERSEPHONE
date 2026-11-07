"""
backend/python/compute/tumor_intelligence/genomic_data.py

Per-cancer genomic data: TCGA expression, copy number, mutations and outcomes through UCSC Xena, gene
annotation from the Human Protein Atlas and cancer gene roles from OncoKB. Files are fetched once
into the git-ignored data/ folder and checked against SHA-256 values pinned in genomic_manifest.json.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import quote

import numpy as np
import pandas as pd

from backend.python.compute.tumor_intelligence.cancer_catalog import CANCERS, CancerType
from backend.python.compute.tumor_intelligence.datasets import DATA_DIR, DatasetSpec

MANIFEST_PATH = Path(__file__).with_name("genomic_manifest.json")
GENOMICS_FOLDER = "tumor_intelligence/genomics"
XENA_HUB = "https://tcga-xena-hub.s3.us-east-1.amazonaws.com/download"
PANCAN_HUB = "https://tcga-pancan-atlas-hub.s3.us-east-1.amazonaws.com/download"
HPA_HOST = "https://v25.proteinatlas.org/download"
ONCOKB_URL = "https://www.oncokb.org/api/v1/utils/cancerGeneList.txt"
GDC_HUB = "https://gdc-hub.s3.us-east-1.amazonaws.com/download"
TOIL_HUB = "https://toil-xena-hub.s3.us-east-1.amazonaws.com/download"
DOWNLOAD_CHUNK_BYTES = 1 << 20

SILENT_EFFECTS = {"Silent", "Intron", "3'UTR", "5'UTR", "3'Flank", "5'Flank", "IGR", "RNA", "lincRNA",
                  "Targeted_Region", "De_novo_Start_InFrame"}
VITAL_TISSUES = ("Heart muscle", "Lung", "Liver", "Kidney", "Cerebral cortex", "Bone marrow")

_XENA_CITATION = "Goldman MJ et al. Nat Biotechnol 2020;38:675-678. TCGA data through UCSC Xena."
SOURCES: Dict[str, Tuple[str, str, str]] = {
    "cdr": (f"{PANCAN_HUB}/Survival_SupplementalTable_S1_20171025_xena_sp", "cdr.tsv",
            "TCGA Clinical Data Resource. Liu J et al. Cell 2018;173:400-416."),
    "mc3": (f"{PANCAN_HUB}/mc3.v0.2.8.PUBLIC.xena.gz", "mc3.tsv.gz",
            "MC3 somatic mutations. Ellrott K et al. Cell Syst 2018;6:271-281."),
    "hpa_genes": (f"{HPA_HOST}/proteinatlas.tsv.zip", "hpa_v25_genes.zip",
                  "Human Protein Atlas v25, CC BY-SA 3.0. Uhlen M et al. Science 2015;347:1260419."),
    "hpa_normal_ihc": (f"{HPA_HOST}/tsv/normal_ihc_data.tsv.zip", "hpa_v25_normal_ihc.zip",
                       "Human Protein Atlas v25 normal tissue immunohistochemistry, CC BY-SA 3.0."),
    "prad_clinical": (f"{XENA_HUB}/{quote('TCGA.PRAD.sampleMap/PRAD_clinicalMatrix', safe='.')}", "prad_clinical.tsv",
                      _XENA_CITATION),
}
# The public MC3 file has no LAML calls, so this cancer uses the original TCGA WUSTL calls.
SOURCES["mutations_LAML"] = (f"{XENA_HUB}/{quote('TCGA.LAML.sampleMap/mutation_wustl', safe='.')}.gz", "mutations/LAML_wustl.tsv.gz",
                             "TCGA Research Network. N Engl J Med 2013;368:2059-2074.")
for _code in CANCERS:
    SOURCES[f"expr_{_code}"] = (f"{XENA_HUB}/{quote(f'TCGA.{_code}.sampleMap/HiSeqV2', safe='.')}.gz",
                                f"expression/{_code}.tsv.gz", _XENA_CITATION)
    SOURCES[f"cnv_{_code}"] = (
        f"{XENA_HUB}/{quote(f'TCGA.{_code}.sampleMap/Gistic2_CopyNumber_Gistic2_all_thresholded.by_genes', safe='.')}.gz",
        f"copy_number/{_code}.tsv.gz", _XENA_CITATION)


# TCGA samples reprocessed by the GDC pipeline, used only to learn the conversion between pipelines.
_GDC_CITATION = "NCI Genomic Data Commons through UCSC Xena. Goldman MJ et al. Nat Biotechnol 2020;38:675-678."
for _code in CANCERS:
    SOURCES[f"star_{_code}"] = (f"{GDC_HUB}/TCGA-{_code}.star_tpm.tsv.gz", f"gdc/tcga/{_code}.star_tpm.tsv.gz", _GDC_CITATION)
SOURCES["gdc_probemap"] = (f"{GDC_HUB}/gencode.v36.annotation.gtf.gene.probemap", "gdc/gencode_v36.probemap", _GDC_CITATION)
# Cohorts from outside TCGA, used only to test locked models.
EXTERNAL_PROJECTS = {
    "CPTAC-3": "Li Y et al. Cancer Cell 2023;41:1397-1406.",
    "CPTAC-2": "Mertins P et al. Nature 2016;534:55-62; Zhang B et al. Cell 2016;166:755-765; Vasaikar S et al. Cell 2019;177:1035-1049.",
    "BEATAML1.0-COHORT": "Tyner JW et al. Nature 2018;562:526-531.",
    "CGCI-HTMCP-CC": "Gagliardi A et al. Nat Commun 2020;11:1-12.",
    "APOLLO-LUAD": "Soltis AR et al. Cell Rep Med 2022;3:100819.",
}
for _project, _citation in EXTERNAL_PROJECTS.items():
    SOURCES[f"ext_expr_{_project}"] = (f"{GDC_HUB}/{_project}.star_tpm.tsv.gz", f"gdc/external/{_project}.star_tpm.tsv.gz", _citation)
    SOURCES[f"ext_clinical_{_project}"] = (f"{GDC_HUB}/{_project}.clinical.tsv.gz", f"gdc/external/{_project}.clinical.tsv.gz", _citation)
for _project in ("CPTAC-3", "CGCI-HTMCP-CC", "APOLLO-LUAD"):
    SOURCES[f"ext_survival_{_project}"] = (f"{GDC_HUB}/{_project}.survival.tsv.gz", f"gdc/external/{_project}.survival.tsv.gz",
                                           EXTERNAL_PROJECTS[_project])
# GTEx healthy tissue and TCGA recomputed by one pipeline, used for the normal samples TCGA lacks.
_TOIL_CITATION = "Vivian J et al. Nat Biotechnol 2017;35:314-316. GTEx Consortium, Science 2020;369:1318-1330."
SOURCES["toil_expression"] = (f"{TOIL_HUB}/TcgaTargetGtex_rsem_gene_tpm.gz", "toil/expression.tsv.gz", _TOIL_CITATION)
SOURCES["toil_phenotype"] = (f"{TOIL_HUB}/TcgaTargetGTEX_phenotype.txt.gz", "toil/phenotype.tsv.gz", _TOIL_CITATION)
SOURCES["toil_probemap"] = (f"{TOIL_HUB}/probeMap%2Fgencode.v23.annotation.gene.probemap", "toil/gencode_v23.probemap", _TOIL_CITATION)


def _manifest() -> Dict[str, str]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def spec_for(name: str) -> DatasetSpec:
    url, relative, citation = SOURCES[name]
    return DatasetSpec(name, url, _manifest()[name], f"{GENOMICS_FOLDER}/{relative}", name, citation)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(DOWNLOAD_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_source(name: str, data_dir: Path = DATA_DIR) -> Path:
    """Like ensure_dataset, but streams to disk because some of these files are over a gigabyte."""
    spec = spec_for(name)
    target = data_dir / spec.relative_path
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        request = urllib.request.Request(spec.url, headers={"User-Agent": "PERSEPHONE-Research/1.0"})
        with urllib.request.urlopen(request, timeout=120) as resp, open(partial, "wb") as handle:
            shutil.copyfileobj(resp, handle, DOWNLOAD_CHUNK_BYTES)
        partial.replace(target)
    actual = _hash_file(target)
    if actual != spec.sha256:
        raise ValueError(f"SHA-256 mismatch for {spec.name} at {target}: expected {spec.sha256}, got {actual}")
    return target


def sample_type(barcode: str) -> str:
    return barcode[13:15]


def site_of(barcode: str) -> str:
    """Tissue source site, the second field of a TCGA barcode."""
    return barcode.split("-")[1]


def patient_of(barcode: str) -> str:
    # GTEx donor ids vary in length, and one donor can give several samples.
    if barcode.startswith("GTEX-"):
        return "-".join(barcode.split("-")[:2])
    return barcode[:12]


@dataclass
class ExpressionMatrix:
    genes: List[str]
    samples: List[str]
    values: np.ndarray


def load_expression(code: str, data_dir: Path = DATA_DIR) -> ExpressionMatrix:
    """log2(normalized RSEM + 1), one row per sample and one column per gene."""
    frame = pd.read_csv(ensure_source(f"expr_{code}", data_dir), sep="\t", index_col=0)
    frame = frame[~frame.index.duplicated()].sort_index().T
    return ExpressionMatrix(frame.columns.tolist(), frame.index.tolist(), frame.values.astype(np.float32))


def load_copy_number(code: str, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """GISTIC2 thresholded calls, genes by samples. 2 is amplification and -2 is deep deletion."""
    frame = pd.read_csv(ensure_source(f"cnv_{code}", data_dir), sep="\t", index_col=0)
    return frame[~frame.index.duplicated()]


def load_outcomes(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    frame = pd.read_csv(ensure_source("cdr", data_dir), sep="\t", low_memory=False)
    frame = frame.rename(columns={"cancer type abbreviation": "cancer", "_PATIENT": "patient"})
    return frame.drop_duplicates("patient")


_ROMAN = {"IV": 4, "III": 3, "II": 2, "I": 1}


def parse_stage(value) -> float:
    match = re.match(r"^\s*Stage\s+(IV|III|II|I)", str(value), flags=re.IGNORECASE)
    return float(_ROMAN[match.group(1).upper()]) if match else np.nan


def parse_grade(value) -> float:
    match = re.match(r"^\s*G([1-4])\s*$", str(value))
    return float(match.group(1)) if match else np.nan


def clinical_table(cancer: CancerType, outcomes: pd.DataFrame, data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """Established prognostic variables that the genomic models have to beat, indexed by patient."""
    rows = outcomes[outcomes["cancer"] == cancer.code].set_index("patient")
    pathologic = rows["ajcc_pathologic_tumor_stage"].map(parse_stage)
    table = pd.DataFrame({
        "age": pd.to_numeric(rows["age_at_initial_pathologic_diagnosis"], errors="coerce"),
        "stage": pathologic.fillna(rows["clinical_stage"].map(parse_stage)),
        "grade": rows["histological_grade"].map(parse_grade),
    })
    if cancer.code == "PRAD":
        extra = pd.read_csv(ensure_source("prad_clinical", data_dir), sep="\t", low_memory=False)
        extra["patient"] = extra["sampleID"].str[:12]
        gleason = pd.to_numeric(extra.drop_duplicates("patient").set_index("patient")["gleason_score"], errors="coerce")
        table["gleason"] = gleason.reindex(table.index)
    return table.dropna(axis=1, how="all")


def robust_genes_path(directory: Path = DATA_DIR / "models" / "tumor_intelligence" / "cancers") -> Path:
    return directory / "robust_genes.json"


def load_robust_genes(directory: Path = DATA_DIR / "models" / "tumor_intelligence" / "cancers") -> Optional[Set[str]]:
    """Genes that agree across RNA-seq pipelines, or None if the bridges have not been fitted."""
    path = robust_genes_path(directory)
    return set(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else None


def load_mutations(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """All coding-region calls with protein_changing and residue position; Silent is kept as background."""
    columns = ["sample", "gene", "effect", "Amino_Acid_Change"]
    frame = pd.concat([pd.read_csv(ensure_source(name, data_dir), sep="\t", usecols=columns) for name in ("mc3", "mutations_LAML")],
                      ignore_index=True)
    frame = frame[(frame["effect"] == "Silent") | ~frame["effect"].isin(SILENT_EFFECTS)].reset_index(drop=True)
    frame["protein_changing"] = frame["effect"] != "Silent"
    frame["residue"] = pd.to_numeric(frame["Amino_Acid_Change"].str.extract(r"^p\.[A-Za-z*]+?(\d+)")[0], errors="coerce")
    return frame[["sample", "gene", "protein_changing", "residue"]]


def load_oncokb(data_dir: Path = DATA_DIR) -> Dict[str, str]:
    """
    Gene role from the live OncoKB gene list. It changes monthly, so it is cached on first use, and
    its hash is recorded in each report rather than pinned.
    """
    target = data_dir / GENOMICS_FOLDER / "oncokb_cancer_genes.tsv"
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(ONCOKB_URL, headers={"User-Agent": "PERSEPHONE-Research/1.0"})
        with urllib.request.urlopen(request, timeout=60) as resp:
            target.write_bytes(resp.read())
    frame = pd.read_csv(target, sep="\t")
    return dict(zip(frame["Hugo Symbol"], frame["Gene Type"].fillna("UNKNOWN")))


def _tissues_of(value) -> List[str]:
    if not isinstance(value, str):
        return []
    return [re.sub(r"\s+\d+$", "", part.split(":")[0].strip()) for part in value.split(";")]


def load_atlas(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """One row per gene with the Atlas annotations used by the per-cancer gene tables."""
    with zipfile.ZipFile(ensure_source("hpa_genes", data_dir)) as archive:
        with archive.open(archive.namelist()[0]) as handle:
            genes = pd.read_csv(handle, sep="\t", low_memory=False)
    genes = genes.drop_duplicates("Gene").set_index("Gene")
    with zipfile.ZipFile(ensure_source("hpa_normal_ihc", data_dir)) as archive:
        with archive.open(archive.namelist()[0]) as handle:
            ihc = pd.read_csv(handle, sep="\t", low_memory=False)
    ihc = ihc[ihc["Level"].isin(["High", "Medium"]) & ihc["Reliability"].isin(["Enhanced", "Supported", "Approved"])
              & ihc["Tissue"].isin(VITAL_TISSUES)]
    vital = ihc.groupby("Gene name")["Tissue"].nunique()

    classes = genes["Protein class"].fillna("")
    atlas = genes[["Reliability (IH)", "Subcellular main location"]].copy()
    atlas.columns = ["ihc_reliability", "location"]
    atlas["fda_target"] = classes.str.contains("FDA approved drug targets", regex=False)
    atlas["potential_target"] = classes.str.contains("Potential drug targets", regex=False)
    atlas["cancer_related"] = classes.str.contains("Cancer-related genes", regex=False)
    atlas["membrane"] = classes.str.contains("Predicted membrane proteins", regex=False)
    atlas["secreted"] = classes.str.contains("Predicted secreted proteins", regex=False)
    atlas["elevated_tissues"] = genes["RNA tissue specific nTPM"].map(_tissues_of)
    atlas["vital_tissues_with_protein"] = vital.reindex(atlas.index).fillna(0).astype(int)
    prognostics = {}
    for cancer in CANCERS.values():
        if cancer.hpa_prognostic:
            prognostics[f"tcga_{cancer.code}"] = genes[f"Cancer prognostics - {cancer.hpa_prognostic} (TCGA)"]
            if cancer.has_validation_column:
                prognostics[f"validation_{cancer.code}"] = genes[f"Cancer prognostics - {cancer.hpa_prognostic} (validation)"]
    return pd.concat([atlas, pd.DataFrame(prognostics)], axis=1)


def atlas_panel(cancer: CancerType, atlas: pd.DataFrame) -> Set[str]:
    """
    Genes the Atlas ties to this organ (normal-tissue RNA) plus its cancer-related class. Neither
    source uses TCGA outcomes, so this panel can select features without leaking the test patients.
    """
    tissues = set(cancer.hpa_tissues)
    organ = atlas["elevated_tissues"].map(lambda names: bool(tissues.intersection(names)))
    return set(atlas.index[organ | atlas["cancer_related"]])
