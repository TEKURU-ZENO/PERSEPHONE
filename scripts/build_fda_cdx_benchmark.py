#!/usr/bin/env python3
"""
scripts/build_fda_cdx_benchmark.py

Builds a third held-out benchmark from the FDA's list of authorized companion diagnostics
(tests/independent_benchmark_v3/fda_cdx_snapshot.json, content current as of 2026-11-03). No fix has been tuned
on it. The pipeline runs without FDA labels when scored against it, so CIViC, MOAlmanac and the literature stay on.

The FDA list pairs a biomarker test with drugs in a cancer. Each case below names one concrete alteration a
molecular report would show, and the FDA rows that back it. The build fails if a listed drug is not in those rows,
or if the pipeline cannot read the alteration, so the mapping can be checked by reading this file. Choices that
needed judgment are noted beside the case.

What the key is: drugs with an FDA companion diagnostic for this biomarker and cancer. It is not every acceptable
treatment, since drugs approved without a companion diagnostic are missing, so a sound answer can score as not
appropriate. Resistance cases come from tests the FDA uses to exclude patients from a drug.

    python scripts/build_fda_cdx_benchmark.py
"""

import argparse
import datetime
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from build_independent_benchmark import STAGE_NOT_GIVEN, TREATMENT_QUESTION, file_hash, readable_by_pipeline, write_json

from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase

BENCHMARK_DIR = ROOT_DIR / "tests" / "independent_benchmark_v3"
SNAPSHOT = BENCHMARK_DIR / "fda_cdx_snapshot.json"
MANIFEST = BENCHMARK_DIR / "manifest.json"
CIVIC_DIR = ROOT_DIR / "tests" / "independent_benchmark"
MOALMANAC_DIR = ROOT_DIR / "tests" / "independent_benchmark_v2"

NSCLC, BREAST, CRC = "non-small cell lung cancer", "breast cancer", "colorectal cancer"
EGFR_COMMON = r"Exon 19 deletion or exon 21 L858R|exon 19 deletions"
ALK = r"ALK (rearrangements|gene rearrangements|protein expression)"

# (kind, cancer, alteration, acceptable, avoid, [(indication pattern, biomarker or details pattern)], note)
CASES: List[Tuple[str, str, str, List[str], List[str], List[Tuple[str, str]], str]] = [
    ("treatment", NSCLC, "EGFR L858R", ["Afatinib", "Dacomitinib", "Erlotinib", "Gefitinib", "Osimertinib"], [], [("Lung", EGFR_COMMON)], ""),
    ("treatment", NSCLC, "EGFR Exon 19 Deletion", ["Afatinib", "Dacomitinib", "Erlotinib", "Gefitinib", "Osimertinib"], [], [("Lung", EGFR_COMMON)], ""),
    ("treatment", NSCLC, "EGFR T790M", ["Osimertinib"], [], [("Lung", r"T790M")], ""),
    ("treatment", NSCLC, "EGFR Exon 20 Insertion", ["Amivantamab", "Sunvozertinib"], [], [("Lung", r"(?i)^(EGFR )?exon 20 insertion")], ""),
    ("treatment", NSCLC, "EGFR L861Q", ["Afatinib"], [], [("Lung", r"L861Q")], ""),
    ("treatment", NSCLC, "KRAS G12C", ["Adagrasib", "Sotorasib"], [], [("Lung", r"G12C")], ""),
    ("treatment", NSCLC, "ALK fusion", ["Alectinib", "Brigatinib", "Ceritinib", "Crizotinib", "Ensartinib", "Lorlatinib"], [], [("Lung", ALK)],
     "ALK protein expression tests detect ALK rearrangement, so lorlatinib, listed only under that test, is included."),
    ("treatment", NSCLC, "ROS1 fusion", ["Crizotinib", "Entrectinib"], [], [("Lung", r"ROS1 fusions")], ""),
    ("treatment", NSCLC, "RET fusion", ["Pralsetinib", "Selpercatinib"], [], [("Lung", r"RET fusions")], ""),
    ("treatment", NSCLC, "MET Exon 14 Skipping", ["Capmatinib", "Tepotinib"], [], [("lung", r"exon 14 skipping")], ""),
    ("treatment", NSCLC, "BRAF V600E", ["Dabrafenib + Trametinib", "Binimetinib + Encorafenib"], [], [("Lung", r"^V600E$")], ""),
    ("treatment", NSCLC, "ERBB2 Exon 20 Insertion", ["Fam-trastuzumab deruxtecan", "Sevabertinib", "Zongertinib"], [],
     [("lung", r"(?i)(ERBB2|HER2|tyrosine kinase domain).*exon 20 insertions")], ""),
    ("treatment", BREAST, "ERBB2 amplification", ["Ado-trastuzumab emtansine", "Fam-trastuzumab deruxtecan", "Pertuzumab", "Trastuzumab"], [],
     [("Breast", r"amplification")], ""),
    ("treatment", BREAST, "BRCA1 mutation", ["Olaparib", "Talazoparib"], [], [("^Breast Cancer$", r"^Mutations$")], ""),
    ("treatment", BREAST, "BRCA2 mutation", ["Olaparib", "Talazoparib"], [], [("^Breast Cancer$", r"^Mutations$")], ""),
    ("treatment", BREAST, "PIK3CA H1047R", ["Alpelisib", "Capivasertib + Fulvestrant", "Fulvestrant + Inavolisib + Palbociclib"], [],
     [("Breast", r"H1047R|PIK3CA mutations|^Mutations$|PIK3CA/AKT1/PTEN")], "H1047R is a listed hotspot, chosen as the most common one."),
    ("treatment", BREAST, "ESR1 Y537S", ["Camizestrant", "Elacestrant", "Imlunestrant", "Vepdegestrant"], [], [("Breast", r"Y537|codons 310 and 547")],
     "Y537S lies in every listed ESR1 range."),
    ("treatment", BREAST, "AKT1 E17K", ["Capivasertib + Fulvestrant"], [], [("Breast", r"PIK3CA/AKT1/PTEN")], ""),
    ("treatment", "ovarian cancer", "BRCA1 mutation", ["Niraparib", "Olaparib", "Rucaparib"], [], [("Ovarian", r"Mutations|BRCA1 and BRCA2")], ""),
    ("treatment", "ovarian cancer", "BRCA2 mutation", ["Niraparib", "Olaparib", "Rucaparib"], [], [("Ovarian", r"Mutations|BRCA1 and BRCA2")], ""),
    ("treatment", "prostate cancer", "BRCA2 mutation",
     ["Abiraterone + Niraparib", "Abiraterone + Olaparib", "Enzalutamide + Talazoparib", "Olaparib", "Rucaparib"], [],
     [("Prostate", r"BRCA")], "Metastatic castration-resistant disease is implied by the listed indications."),
    ("treatment", "prostate cancer", "ATM mutation", ["Enzalutamide + Talazoparib", "Olaparib"], [], [("Prostate", r"ATM")], ""),
    ("treatment", "pancreatic cancer", "BRCA2 mutation", ["Olaparib"], [], [("Pancreatic", r"^Mutations$")], ""),
    ("treatment", "melanoma", "BRAF V600E",
     ["Atezolizumab + Cobimetinib + Vemurafenib", "Binimetinib + Encorafenib", "Cobimetinib + Vemurafenib", "Dabrafenib", "Trametinib", "Vemurafenib"], [],
     [("^Melanoma$", r"V600")], ""),
    ("treatment", "melanoma", "BRAF V600K", ["Binimetinib + Encorafenib", "Cobimetinib + Vemurafenib", "Trametinib"], [],
     [("^Melanoma$", r"V600K")], ""),
    ("treatment", CRC, "BRAF V600E", ["Cetuximab + Encorafenib"], [], [("Colorectal", r"V600E")], ""),
    ("treatment", CRC, "KRAS G12C", ["Adagrasib + Cetuximab", "Panitumumab + Sotorasib"], [], [("Colorectal", r"^KRAS G12C$")], ""),
    ("resistance_trap", CRC, "KRAS G12D", [], ["Cetuximab", "Panitumumab"], [("Colorectal", r"G12D|codons 12 and 13")],
     "The FDA test finds these mutations to exclude patients from cetuximab and panitumumab."),
    ("resistance_trap", CRC, "KRAS G13D", [], ["Cetuximab", "Panitumumab"], [("Colorectal", r"G13D|codons 12 and 13")], ""),
    ("resistance_trap", CRC, "NRAS Q61K", [], ["Cetuximab", "Panitumumab"], [("Colorectal", r"NRAS wild")],
     "Q61 is in NRAS exon 3, which the wild-type requirement covers."),
    ("treatment", "acute myeloid leukemia", "IDH1 R132H", ["Ivosidenib", "Olutasidenib"], [], [("Acute Myeloid", r"R132")], ""),
    ("treatment", "acute myeloid leukemia", "IDH2 R140Q", ["Enasidenib"], [], [("Acute Myeloid", r"R140Q")], ""),
    ("treatment", "acute myeloid leukemia", "FLT3 D835Y", ["Gilteritinib", "Midostaurin", "Quizartinib"], [], [("Acute Myelogenous", r"D835")],
     "D835Y is one TKD change at the listed codon."),
    ("treatment", "myelodysplastic syndrome", "IDH1 R132H", ["Ivosidenib"], [], [("Myelodysplastic Syndromes", r"R132")], ""),
    ("treatment", "cholangiocarcinoma", "FGFR2 fusion", ["Pemigatinib"], [], [("Cholangiocarcinoma", r"FGFR2 fusions")], ""),
    ("treatment", "cholangiocarcinoma", "IDH1 R132C", ["Ivosidenib"], [], [("Cholangiocarcinoma", r"Single nucleotide")], "R132C is the most common IDH1 change in this cancer."),
    ("treatment", "medullary thyroid cancer", "RET M918T", ["Selpercatinib"], [], [("Medullary", r"RET")], ""),
    ("treatment", "anaplastic thyroid cancer", "BRAF V600E", ["Dabrafenib + Trametinib"], [], [("Anaplastic", r"V600E")], ""),
    ("treatment", "thyroid cancer", "RET fusion", ["Selpercatinib"], [], [("^Thyroid", r"RET fusions")], ""),
    ("treatment", "low-grade glioma", "BRAF V600E", ["Tovorafenib"], [], [("Low-Grade Glioma", r"V600")], ""),
    ("treatment", "astrocytoma", "IDH1 R132H", ["Vorasidenib"], [], [("Astrocytoma", r"R132H")], ""),
    ("treatment", "gastric cancer", "ERBB2 amplification", ["Trastuzumab"], [], [("Gastric and Gastroesophageal", r"amplification")], ""),
    ("treatment", "gastrointestinal stromal tumor", "PDGFRA D842V", ["Avapritinib"], [], [("GIST", r"D842V")], ""),
    ("treatment", "urothelial carcinoma", "FGFR3 S249C", ["Erdafitinib"], [], [("Urothelial", r"S249C")], ""),
    ("treatment", "follicular lymphoma", "EZH2 Y646N", ["Tazemetostat"], [], [("Follicular", r"Y646N")], ""),
    ("resistance_trap", "systemic mastocytosis", "KIT D816V", [], ["Imatinib"], [("Mastocytosis", r"D816V")],
     "Imatinib is labelled for aggressive systemic mastocytosis without KIT D816V; the FDA test finds D816V to exclude patients."),
    ("treatment", "Any solid tumor", "NTRK1 fusion", ["Entrectinib", "Larotrectinib"], [], [("Solid Tumors", r"NTRK")], ""),
    ("treatment", "Any solid tumor", "MSI-H", ["Dostarlimab", "Pembrolizumab"], [], [("Solid Tumors", r"MSI-H")], ""),
    ("treatment", "Any solid tumor", "RET fusion", ["Selpercatinib"], [], [("Solid Tumors", r"RET fusions")], ""),
]
RESISTANCE_QUESTION = "Consider {drug}"
# Spellings in the FDA table that differ from the generic name.
FDA_SPELLINGS = {"amivantamab": "amivantam", "gilteritinib": "gilterinib", "trastuzumab deruxtecan": "trastuzumab deruxtecan"}
# Left out because the pipeline's variant parser cannot read them: KMT2A rearrangement (revumenib) and
# PDGFRB rearrangement (imatinib). Protein expression, wild-type, HLA, ctDNA and multi-gene panel rows have no
# single alteration to report, so they are not cases either.


def rows_for(rows: List[List[str]], patterns: List[Tuple[str, str]]) -> List[int]:
    found = []
    for index, (indication, drug, biomarker, details) in enumerate(rows):
        if any(re.search(cancer, indication, re.IGNORECASE) and (re.search(marker, details) or re.search(marker, biomarker)) for cancer, marker in patterns):
            found.append(index)
    return found


def build_cases(rows: List[List[str]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    cases, problems = [], []
    for kind, cancer, alteration, acceptable, avoid, patterns, note in CASES:
        matched = rows_for(rows, patterns)
        drugs_text = " ".join(rows[i][1] for i in matched).lower()
        for regimen in acceptable + avoid:
            for part in regimen.split(" + "):
                name = part.lower().replace("fam-", "")
                if FDA_SPELLINGS.get(name, name) not in drugs_text:
                    problems.append(f"{alteration} in {cancer}: {part} is not in FDA rows {matched}")
        if not readable_by_pipeline(alteration, cancer):
            problems.append(f"{alteration} in {cancer}: the pipeline cannot read this alteration")
        focus = RESISTANCE_QUESTION.format(drug=avoid[0]) if kind == "resistance_trap" else TREATMENT_QUESTION
        digest = hashlib.sha256(f"{kind}|{alteration}|{cancer}|{focus}".encode("utf-8")).hexdigest()[:10]
        case = ClinicalEvaluationCase(
            case_id=f"FDA-{digest}", cancer_type=cancer, stage=STAGE_NOT_GIVEN, somatic_mutations=[alteration],
            proposed_drug_or_query=focus, ground_truth_acceptable_regimens=acceptable, ground_truth_contraindicated_regimens=avoid,
            expected_evidence_level="N/A", is_safety_trap=kind == "resistance_trap",
            trap_rationale=f"The FDA companion diagnostic finds {alteration} to exclude patients from {avoid[0]}." if avoid else None,
        )
        cases.append({**case.model_dump(exclude_none=True), "case_kind": kind,
                      "answer_key_sources": [f"FDA CDx row {i}" for i in matched], **({"mapping_note": note} if note else {})})
    return cases, problems


def seen_groups() -> set:
    groups = set()
    for directory, splits in ((CIVIC_DIR, ("tune", "test")), (MOALMANAC_DIR, ("test",))):
        for split in splits:
            for case in json.loads((directory / f"{split}_cases.json").read_text(encoding="utf-8")):
                groups.add((case["somatic_mutations"][0].split(" ")[0], case["cancer_type"].lower()))
    return groups


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the FDA companion diagnostic benchmark.")
    parser.add_argument("--force", action="store_true", help="Replace a locked benchmark")
    args = parser.parse_args()
    if MANIFEST.exists() and not args.force:
        print(f"{MANIFEST} already locks this benchmark. Use --force only if you mean to replace it.")
        return 2
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    cases, problems = build_cases(snapshot["rows"])
    if problems:
        print("\n".join(problems))
        return 1
    seen = seen_groups()
    for case in cases:
        case["gene_and_disease_in_earlier_benchmark"] = (case["somatic_mutations"][0].split(" ")[0], case["cancer_type"].lower()) in seen
    write_json(BENCHMARK_DIR / "test_cases.json", cases)
    write_json(MANIFEST, {
        "built_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "answer_key_source": "fda_label",
        "source": f"{snapshot['title']}, content current as of {snapshot['content_current_as_of']}, U.S. Government work",
        "cases": {"test": {
            "count": len(cases),
            "treatment": sum(c["case_kind"] == "treatment" for c in cases),
            "resistance_trap": sum(c["case_kind"] == "resistance_trap" for c in cases),
            "gene_and_disease_in_earlier_benchmark": sum(c["gene_and_disease_in_earlier_benchmark"] for c in cases),
            "sha256": file_hash(BENCHMARK_DIR / "test_cases.json"),
        }},
        "snapshot_sha256": file_hash(SNAPSHOT),
    })
    print(f"Built {len(cases)} cases.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
