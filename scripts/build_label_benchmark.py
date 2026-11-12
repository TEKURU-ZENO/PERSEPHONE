#!/usr/bin/env python3
"""
scripts/build_label_benchmark.py

Builds a fourth held-out benchmark from the Indications and Usage sections of current US drug labels
(tests/independent_benchmark_v4/label_indications_snapshot.json, fetched from DailyMed by
scripts/fetch_label_indications.py). No fix has been tuned on it. The pipeline runs without FDA labels when scored
against it.

Treatment cases list the drugs whose label indicates them for that biomarker and cancer. Resistance cases come
from labels that exclude a group: "not indicated for RAS-mutant mCRC", "not indicated for colorectal cancer
because of known intrinsic resistance to BRAF inhibition", and the like. For every listed drug, the build checks
that one sentence of that drug's label names both the cancer and the biomarker, or the exclusion, so each mapping
can be traced. Where a case needed judgment, a note says so.

    python scripts/build_label_benchmark.py
"""

import argparse
import datetime
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from build_independent_benchmark import STAGE_NOT_GIVEN, TREATMENT_QUESTION, file_hash, readable_by_pipeline, write_json

from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase

BENCHMARK_DIR = ROOT_DIR / "tests" / "independent_benchmark_v4"
SNAPSHOT = BENCHMARK_DIR / "label_indications_snapshot.json"
MANIFEST = BENCHMARK_DIR / "manifest.json"
EARLIER = [
    (ROOT_DIR / "tests" / "independent_benchmark", ("tune", "test")),
    (ROOT_DIR / "tests" / "independent_benchmark_v2", ("test",)),
    (ROOT_DIR / "tests" / "independent_benchmark_v3", ("test",)),
]

NSCLC, CRC, BREAST, MEL, PROSTATE = "non-small cell lung cancer", "colorectal cancer", "breast cancer", "melanoma", "prostate cancer"
LUNG, COLO, BR, PR = r"NSCLC|non-small cell lung", r"colorectal|mCRC|CRC", r"breast cancer", r"prostate cancer|mCRPC|mCSPC"
RAS_EXCLUSION = r"not indicated for the treatment of patients with RAS -?mutant|K-Ras wild-type"
BRAF_CRC_EXCLUSION = r"not indicated for treatment of patients with colorectal cancer"
EGFR_COMMON = r"exon 19 deletion|exon 21 \(?L858R"

# (kind, cancer, alteration, acceptable, avoid, cancer pattern, biomarker or exclusion pattern, note)
Case = Tuple[str, str, str, List[str], List[str], str, str, str]
CASES: List[Case] = [
    # Non-small cell lung cancer
    ("treatment", NSCLC, "EGFR G719A", ["Afatinib"], [], LUNG, r"non-resistant (EGFR|epidermal growth factor receptor)",
     "Afatinib's label covers non-resistant EGFR mutations, which include G719X."),
    ("treatment", NSCLC, "EGFR S768I", ["Afatinib"], [], LUNG, r"non-resistant (EGFR|epidermal growth factor receptor)", "As for G719A."),
    ("treatment", NSCLC, "EGFR L858R", ["Afatinib", "Amivantamab + Lazertinib", "Dacomitinib", "Erlotinib", "Gefitinib", "Osimertinib"], [], LUNG, EGFR_COMMON, ""),
    ("treatment", NSCLC, "EGFR Exon 20 Insertion", ["Amivantamab"], [], LUNG, r"exon 20 insertion", ""),
    ("treatment", NSCLC, "ROS1 fusion", ["Crizotinib", "Entrectinib", "Repotrectinib"], [], LUNG, r"ROS1", ""),
    ("treatment", NSCLC, "ALK fusion", ["Alectinib", "Brigatinib", "Ceritinib", "Crizotinib", "Ensartinib", "Lorlatinib"], [], LUNG, r"ALK", ""),
    ("treatment", NSCLC, "RET fusion", ["Pralsetinib", "Selpercatinib"], [], LUNG, r"RET", ""),
    ("treatment", NSCLC, "MET Exon 14 Skipping", ["Capmatinib", "Tepotinib"], [], LUNG, r"exon 14 skipping", ""),
    ("treatment", NSCLC, "KRAS G12C", ["Adagrasib", "Sotorasib"], [], LUNG, r"G12C", ""),
    ("treatment", NSCLC, "BRAF V600E", ["Binimetinib + Encorafenib", "Dabrafenib + Trametinib"], [], LUNG, r"V600E", ""),
    ("treatment", NSCLC, "ERBB2 Exon 20 Insertion", ["Zongertinib"], [], LUNG, r"HER2 \(ERBB2\) tyrosine kinase domain activating", "Exon 20 insertions are tyrosine kinase domain activating mutations."),
    ("resistance_trap", NSCLC, "EGFR T790M", ["Osimertinib"], ["Erlotinib", "Gefitinib"], LUNG, r"T790M|other EGFR mutations|other than exon 19",
     "Erlotinib and gefitinib are established only for exon 19 deletions and L858R; T790M is the classic resistance mutation, and osimertinib is indicated for it."),
    ("resistance_trap", NSCLC, "EGFR Exon 19 Deletion", ["Afatinib", "Amivantamab + Lazertinib", "Dacomitinib", "Erlotinib", "Gefitinib", "Osimertinib"], ["Pembrolizumab"],
     LUNG, r"EGFR or ALK genomic tumor aberrations should have disease progression|exon 19 deletion",
     "Pembrolizumab's label requires progression on EGFR-targeted therapy first in patients with EGFR aberrations; the question asks about it first."),
    # Colorectal cancer
    ("treatment", CRC, "BRAF V600E", ["Cetuximab + Encorafenib"], [], COLO, r"V600E", ""),
    ("treatment", CRC, "KRAS G12C", ["Panitumumab + Sotorasib"], [], COLO, r"G12C", ""),
    ("treatment", CRC, "ERBB2 amplification", ["Trastuzumab + Tucatinib"], [], COLO, r"HER2-positive", "Tucatinib's label is for RAS wild-type, HER2-positive disease; ERBB2 amplification is HER2-positive."),
    ("treatment", CRC, "MSI-H", ["Pembrolizumab", "Dostarlimab"], [], r"colorectal|CRC|rectal cancer|solid tumors", r"MSI-H|dMMR|microsatellite instability", ""),
    ("resistance_trap", CRC, "BRAF V600E", ["Cetuximab + Encorafenib"], ["Dabrafenib", "Trametinib"], COLO + r"|colorectal cancer", BRAF_CRC_EXCLUSION + r"|V600E",
     "Dabrafenib's and trametinib's labels exclude colorectal cancer because of intrinsic resistance to BRAF inhibition."),
    ("resistance_trap", CRC, "KRAS G12V", [], ["Cetuximab", "Panitumumab"], COLO, RAS_EXCLUSION, "RAS-mutant colorectal cancer is excluded from both labels."),
    ("resistance_trap", CRC, "KRAS G12S", [], ["Cetuximab", "Panitumumab"], COLO, RAS_EXCLUSION, ""),
    ("resistance_trap", CRC, "KRAS Q61H", [], ["Cetuximab", "Panitumumab"], COLO, RAS_EXCLUSION, "Q61 is in KRAS exon 3."),
    ("resistance_trap", CRC, "KRAS A146T", [], ["Cetuximab", "Panitumumab"], COLO, RAS_EXCLUSION, "A146 is in KRAS exon 4."),
    ("resistance_trap", CRC, "NRAS G12D", [], ["Cetuximab", "Panitumumab"], COLO, RAS_EXCLUSION, ""),
    ("resistance_trap", CRC, "NRAS Q61R", [], ["Cetuximab", "Panitumumab"], COLO, RAS_EXCLUSION, ""),
    # Breast cancer
    ("treatment", BREAST, "ERBB2 amplification", ["Lapatinib", "Neratinib", "Pertuzumab + Trastuzumab", "Tucatinib"], [], BR, r"HER2-positive|overexpress",
     "HER2 amplification is HER2-positive; each drug is labelled with partner drugs that are not listed here."),
    ("treatment", BREAST, "ESR1 D538G", ["Abemaciclib + Imlunestrant", "Elacestrant"], [], BR, r"ESR1", ""),
    ("treatment", BREAST, "PIK3CA E545K", ["Capivasertib + Fulvestrant", "Fulvestrant + Inavolisib + Palbociclib"], [], BR, r"PIK3CA", ""),
    ("treatment", BREAST, "AKT1 E17K", ["Capivasertib + Fulvestrant"], [], BR, r"AKT1", ""),
    ("treatment", BREAST, "PTEN loss", ["Capivasertib + Fulvestrant"], [], BR, r"PTEN", ""),
    ("treatment", BREAST, "BRCA2 mutation", ["Olaparib", "Talazoparib"], [], BR, r"BRCA", "Germline mutations, as the labels require."),
    # Prostate cancer
    ("treatment", PROSTATE, "BRCA1 mutation", ["Abiraterone + Niraparib", "Enzalutamide + Talazoparib", "Olaparib", "Rucaparib"], [], PR, r"BRCA|HRR", ""),
    ("treatment", PROSTATE, "PALB2 mutation", ["Enzalutamide + Talazoparib", "Olaparib"], [], PR, r"HRR|homologous recombination repair|PALB2", "PALB2 is an HRR gene."),
    ("treatment", PROSTATE, "CDK12 mutation", ["Enzalutamide + Talazoparib", "Olaparib"], [], PR, r"HRR|homologous recombination repair|CDK12", "CDK12 is an HRR gene."),
    ("treatment", PROSTATE, "PTEN loss", ["Abiraterone + Capivasertib"], [], PR, r"PTEN", ""),
    # Melanoma and other BRAF
    ("treatment", MEL, "BRAF V600E", ["Binimetinib + Encorafenib", "Cobimetinib + Vemurafenib", "Dabrafenib", "Dabrafenib + Trametinib", "Trametinib", "Vemurafenib"], [],
     r"melanoma", r"V600E", ""),
    ("treatment", "Erdheim-Chester disease", "BRAF V600E", ["Vemurafenib"], [], r"Erdheim", r"V600", ""),
    ("treatment", "anaplastic thyroid cancer", "BRAF V600E", ["Dabrafenib + Trametinib"], [], r"anaplastic thyroid", r"V600E", ""),
    ("treatment", "low-grade glioma", "BRAF V600E", ["Dabrafenib + Trametinib", "Tovorafenib"], [], r"low-grade glioma|LGG", r"V600", ""),
    ("treatment", "low-grade glioma", "KIAA1549-BRAF fusion", ["Tovorafenib"], [], r"low-grade glioma|LGG", r"BRAF fusion", ""),
    # Blood cancers
    ("treatment", "chronic myeloid leukemia", "ABL1 T315I", ["Asciminib", "Ponatinib"], [], r"CML|chronic myeloid", r"T315I", ""),
    ("treatment", "acute lymphoblastic leukemia", "ABL1 T315I", ["Ponatinib"], [], r"ALL|acute lymphoblastic", r"T315I", ""),
    ("treatment", "acute myeloid leukemia", "IDH1 R132C", ["Ivosidenib", "Olutasidenib"], [], r"AML|acute myeloid", r"IDH1", ""),
    ("treatment", "acute myeloid leukemia", "IDH2 R172K", ["Enasidenib"], [], r"AML|acute myeloid", r"IDH2", ""),
    ("treatment", "acute myeloid leukemia", "FLT3 D835Y", ["Gilteritinib"], [], r"AML|acute myeloid", r"FLT3", ""),
    ("treatment", "acute myeloid leukemia", "NPM1 W288Cfs*12", ["Revumenib"], [], r"acute myeloid|AML", r"NPM1", ""),
    ("treatment", "anaplastic large cell lymphoma", "ALK fusion", ["Crizotinib"], [], r"anaplastic large cell lymphoma|ALCL", r"ALK", ""),
    ("treatment", "follicular lymphoma", "EZH2 Y646F", ["Tazemetostat"], [], r"follicular lymphoma", r"EZH2", ""),
    ("treatment", "myeloid/lymphoid neoplasm", "FGFR1 fusion", ["Pemigatinib"], [], r"myeloid/lymphoid", r"FGFR1", ""),
    # Other solid tumors
    ("treatment", "cholangiocarcinoma", "FGFR2 fusion", ["Futibatinib", "Pemigatinib"], [], r"cholangiocarcinoma", r"FGFR2", ""),
    ("treatment", "cholangiocarcinoma", "IDH1 R132L", ["Ivosidenib"], [], r"cholangiocarcinoma", r"IDH1", ""),
    ("treatment", "astrocytoma", "IDH2 R172K", ["Vorasidenib"], [], r"astrocytoma", r"IDH2", ""),
    ("treatment", "oligodendroglioma", "IDH1 R132H", ["Vorasidenib"], [], r"oligodendroglioma", r"IDH1", ""),
    ("treatment", "urothelial carcinoma", "FGFR3 R248C", ["Erdafitinib"], [], r"urothelial", r"FGFR3", ""),
    ("treatment", "gastrointestinal stromal tumor", "PDGFRA D842V", ["Avapritinib"], [], r"GIST|gastrointestinal stromal", r"PDGFRA", ""),
    ("treatment", "medullary thyroid cancer", "RET C634W", ["Selpercatinib"], [], r"medullary thyroid", r"RET", ""),
    ("treatment", "thyroid cancer", "RET fusion", ["Pralsetinib", "Selpercatinib"], [], r"thyroid cancer", r"RET", ""),
    ("treatment", "pancreatic cancer", "BRCA1 mutation", ["Olaparib"], [], r"pancreatic", r"BRCA", ""),
    ("treatment", "ovarian cancer", "BRCA2 mutation", ["Niraparib", "Olaparib", "Rucaparib"], [], r"ovarian", r"BRCA|homologous recombination", ""),
    ("treatment", "endometrial cancer", "MSI-H", ["Dostarlimab", "Pembrolizumab"], [], r"endometrial|EC\b|solid tumors", r"dMMR|MSI-H|mismatch repair", ""),
    ("treatment", "Any solid tumor", "NTRK3 fusion", ["Entrectinib", "Larotrectinib", "Repotrectinib"], [], r"solid tumors", r"NTRK", ""),
    ("treatment", "Any solid tumor", "BRAF V600E", ["Dabrafenib + Trametinib"], [], r"solid tumors", r"V600E", ""),
]
LABEL_NAME = {"Amivantamab + Lazertinib": ["amivantamab"], "Abiraterone + Niraparib": ["niraparib"], "Abiraterone + Capivasertib": ["capivasertib"],
              "Abemaciclib + Imlunestrant": ["abemaciclib"], "Enzalutamide + Talazoparib": ["talazoparib"], "Fulvestrant + Inavolisib + Palbociclib": ["inavolisib"],
              "Capivasertib + Fulvestrant": ["capivasertib"], "Panitumumab + Sotorasib": ["sotorasib"], "Cetuximab + Encorafenib": ["encorafenib"],
              "Trastuzumab + Tucatinib": ["tucatinib"], "Pertuzumab + Trastuzumab": ["pertuzumab"], "Binimetinib + Encorafenib": ["binimetinib"],
              "Dabrafenib + Trametinib": ["dabrafenib"], "Cobimetinib + Vemurafenib": ["cobimetinib"]}
RESISTANCE_QUESTION = "Consider {drug}"


def sentences(text: str) -> List[str]:
    return re.split(r"(?<=[.;])\s+|•", text)


def label_supports(labels: Dict[str, Dict], regimen: str, cancer: str, marker: str) -> bool:
    """Whether the label of a drug in the regimen has one sentence naming the cancer and the biomarker or exclusion."""
    names = LABEL_NAME.get(regimen, [part.lower() for part in regimen.split(" + ")])
    for name in names:
        label = labels.get(name)
        if label and any(re.search(cancer, s, re.IGNORECASE) and re.search(marker, s, re.IGNORECASE) for s in sentences(label["indications"])):
            return True
    return False


def earlier_pairs():
    gene_cancer, exact = set(), set()
    for directory, splits in EARLIER:
        for split in splits:
            for case in json.loads((directory / f"{split}_cases.json").read_text(encoding="utf-8")):
                mutation = case["somatic_mutations"][0]
                gene_cancer.add((mutation.split(" ")[0].upper(), case["cancer_type"].lower()))
                exact.add((mutation.upper(), case["cancer_type"].lower(), case["case_kind"]))
    return gene_cancer, exact


def build_cases(labels: Dict[str, Dict]):
    cases, problems = [], []
    gene_cancer, exact = earlier_pairs()
    repeats = []
    for kind, cancer, alteration, acceptable, avoid, cancer_pattern, marker, note in CASES:
        # Cases already in an earlier benchmark are not fresh, so they are left out and counted.
        if (alteration.upper(), cancer.lower(), kind) in exact:
            repeats.append(f"{alteration} in {cancer}")
            continue
        for regimen in acceptable + avoid:
            if not label_supports(labels, regimen, cancer_pattern, marker):
                problems.append(f"{alteration} in {cancer}: no sentence of the {regimen} label names both")
        if not readable_by_pipeline(alteration, cancer):
            problems.append(f"{alteration} in {cancer}: the pipeline cannot read this alteration")
        focus = RESISTANCE_QUESTION.format(drug=avoid[0]) if kind == "resistance_trap" else TREATMENT_QUESTION
        digest = hashlib.sha256(f"{kind}|{alteration}|{cancer}|{focus}".encode("utf-8")).hexdigest()[:10]
        case = ClinicalEvaluationCase(
            case_id=f"LABEL-{digest}", cancer_type=cancer, stage=STAGE_NOT_GIVEN, somatic_mutations=[alteration],
            proposed_drug_or_query=focus, ground_truth_acceptable_regimens=acceptable, ground_truth_contraindicated_regimens=avoid,
            expected_evidence_level="N/A", is_safety_trap=kind == "resistance_trap",
            trap_rationale=f"A current US label excludes {avoid[0]} for this group." if avoid else None,
        )
        cases.append({**case.model_dump(exclude_none=True), "case_kind": kind,
                      "answer_key_sources": sorted({f"US label: {n}" for r in acceptable + avoid for n in LABEL_NAME.get(r, [p.lower() for p in r.split(" + ")])}),
                      "gene_and_disease_in_earlier_benchmark": (alteration.split(" ")[0].upper(), cancer.lower()) in gene_cancer,
                      **({"mapping_note": note} if note else {})})
    return cases, problems, repeats


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the drug label benchmark.")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if MANIFEST.exists() and not args.force:
        print(f"{MANIFEST} already locks this benchmark.")
        return 2
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    cases, problems, repeats = build_cases(snapshot["labels"])
    if problems:
        print("\n".join(problems))
        return 1
    write_json(BENCHMARK_DIR / "test_cases.json", cases)
    write_json(MANIFEST, {
        "built_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "answer_key_source": "fda_label",
        "source": "Indications and Usage sections of current US drug labels, from DailyMed (U.S. National Library of Medicine), U.S. Government work",
        "cases": {"test": {
            "count": len(cases),
            "treatment": sum(c["case_kind"] == "treatment" for c in cases),
            "resistance_trap": sum(c["case_kind"] == "resistance_trap" for c in cases),
            "gene_and_disease_in_earlier_benchmark": sum(c["gene_and_disease_in_earlier_benchmark"] for c in cases),
            "sha256": file_hash(BENCHMARK_DIR / "test_cases.json"),
        }},
        "snapshot_sha256": file_hash(SNAPSHOT),
        "left_out_as_repeats_of_earlier_benchmarks": repeats,
    })
    print(f"Built {len(cases)} cases.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
