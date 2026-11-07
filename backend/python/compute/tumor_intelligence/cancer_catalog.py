"""
backend/python/compute/tumor_intelligence/cancer_catalog.py

The 33 TCGA cancer types and how each one maps onto Human Protein Atlas tissue names.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class CancerType:
    code: str
    name: str
    hpa_tissues: Tuple[str, ...]
    # Column in the Atlas gene table. The "(TCGA)" columns come from these same patients, so they
    # are shown as description only and never used as model inputs.
    hpa_prognostic: Optional[str] = None
    has_validation_column: bool = False
    endpoint: str = "PFI"
    primary_sample_types: Tuple[str, ...] = ("01",)


_ROWS = [
    ("ACC", "Adrenocortical carcinoma", ("adrenal gland",), None, False),
    ("BLCA", "Bladder urothelial carcinoma", ("urinary bladder",), "Bladder Urothelial Carcinoma", False),
    ("BRCA", "Breast invasive carcinoma", ("breast",), "Breast Invasive Carcinoma", True),
    ("CESC", "Cervical squamous cell carcinoma and endocervical adenocarcinoma", ("cervix", "vagina"),
     "Cervical Squamous Cell Carcinoma and Endocervical Adenocarcinoma", False),
    ("CHOL", "Cholangiocarcinoma", ("gallbladder", "liver"), None, False),
    ("COAD", "Colon adenocarcinoma", ("intestine",), "Colon Adenocarcinoma", True),
    ("DLBC", "Diffuse large B-cell lymphoma", ("lymphoid tissue",), None, False),
    ("ESCA", "Esophageal carcinoma", ("esophagus",), None, False),
    ("GBM", "Glioblastoma multiforme", ("brain",), "Glioblastoma Multiforme", True),
    ("HNSC", "Head and neck squamous cell carcinoma", ("tongue", "salivary gland"),
     "Head and Neck Squamous Cell Carcinoma", False),
    ("KICH", "Kidney chromophobe", ("kidney",), "Kidney Chromophobe", False),
    ("KIRC", "Kidney renal clear cell carcinoma", ("kidney",), "Kidney Renal Clear Cell Carcinoma", True),
    ("KIRP", "Kidney renal papillary cell carcinoma", ("kidney",), "Kidney Renal Papillary Cell Carcinoma", False),
    ("LAML", "Acute myeloid leukemia", ("bone marrow",), None, False),
    ("LGG", "Lower grade glioma", ("brain",), None, False),
    ("LIHC", "Liver hepatocellular carcinoma", ("liver",), "Liver Hepatocellular Carcinoma", True),
    ("LUAD", "Lung adenocarcinoma", ("lung",), "Lung Adenocarcinoma", True),
    ("LUSC", "Lung squamous cell carcinoma", ("lung",), "Lung Squamous Cell Carcinoma", True),
    ("MESO", "Mesothelioma", ("lung",), None, False),
    ("OV", "Ovarian serous cystadenocarcinoma", ("ovary", "fallopian tube"), "Ovary Serous Cystadenocarcinoma", True),
    ("PAAD", "Pancreatic adenocarcinoma", ("pancreas",), "Pancreatic Adenocarcinoma", True),
    ("PCPG", "Pheochromocytoma and paraganglioma", ("adrenal gland",), None, False),
    ("PRAD", "Prostate adenocarcinoma", ("prostate",), "Prostate Adenocarcinoma", False),
    ("READ", "Rectum adenocarcinoma", ("intestine",), "Rectum Adenocarcinoma", True),
    ("SARC", "Sarcoma", ("smooth muscle", "adipose tissue"), None, False),
    ("SKCM", "Skin cutaneous melanoma", ("skin",), "Skin Cutaneous Melanoma", False),
    ("STAD", "Stomach adenocarcinoma", ("stomach",), "Stomach Adenocarcinoma", False),
    ("TGCT", "Testicular germ cell tumor", ("testis",), "Testicular Germ Cell Tumor", False),
    ("THCA", "Thyroid carcinoma", ("thyroid gland",), "Thyroid Carcinoma", False),
    ("THYM", "Thymoma", ("lymphoid tissue",), None, False),
    ("UCEC", "Uterine corpus endometrial carcinoma", ("endometrium",), "Uterine Corpus Endometrial Carcinoma", False),
    ("UCS", "Uterine carcinosarcoma", ("endometrium",), None, False),
    ("UVM", "Uveal melanoma", ("retina",), None, False),
]

# Liu et al., Cell 2018 advise progression-free interval for most TCGA types. LAML has no such
# endpoint and uses overall survival. Melanoma was mostly collected as metastases.
_ENDPOINT = {"LAML": "OS"}
_SAMPLE_TYPES = {"LAML": ("03",), "SKCM": ("01", "06")}

CANCERS: Dict[str, CancerType] = {
    code: CancerType(code, name, tissues, prognostic, validation, _ENDPOINT.get(code, "PFI"),
                     _SAMPLE_TYPES.get(code, ("01",)))
    for code, name, tissues, prognostic, validation in _ROWS
}


def get_cancer(code: str) -> CancerType:
    key = str(code or "").upper()
    if key not in CANCERS:
        raise ValueError(f"Unknown cancer type: {code}. Expected a TCGA code such as BRCA.")
    return CANCERS[key]
