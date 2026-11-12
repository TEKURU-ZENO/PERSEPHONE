#!/usr/bin/env python3
"""
scripts/build_cgi_benchmark.py

Builds a fifth held-out benchmark from the Cancer Genome Interpreter's Cancer Biomarkers database (CC0 1.0, last
updated 2022-10-17), curated in Barcelona by people with no connection to PERSEPHONE, for a head-to-head between
PERSEPHONE and an outside model.

Only rows backed by guidelines (FDA, NCCN, European LeukemiaNet) or late-phase trials are used, with one gene and a
named drug. Alterations are written the way the source states them: a row covering any mutation in a gene becomes
"GENE mutation" and any fusion becomes "GENE fusion"; no specific variant is chosen on the source's behalf. Rows listing
several variants with the same answer become one case, picked by hash, so one row cannot fill the set. Any case whose
alteration, cancer and kind already appear in an earlier benchmark is left out and counted.

    python scripts/build_cgi_benchmark.py --snapshot path/to/cgi_biomarkers_latest.tsv
"""

import argparse
import csv
import datetime
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from build_independent_benchmark import STAGE_NOT_GIVEN, TREATMENT_QUESTION, readable_by_pipeline, write_json

from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase
from backend.python.compute.evidence_rag.retrieval import disease_of

BENCHMARK_DIR = ROOT_DIR / "tests" / "independent_benchmark_v5"
SNAPSHOT = BENCHMARK_DIR / "cgi_biomarkers_snapshot.tsv"
SOURCE_URL = "https://www.cancergenomeinterpreter.org/2021/data/biomarkers/cgi_biomarkers_latest.tsv"
EARLIER = [
    (ROOT_DIR / "tests" / "independent_benchmark", ("tune", "test")),
    (ROOT_DIR / "tests" / "independent_benchmark_v2", ("test",)),
    (ROOT_DIR / "tests" / "independent_benchmark_v3", ("test",)),
    (ROOT_DIR / "tests" / "independent_benchmark_v4", ("test",)),
]
HIGH_EVIDENCE = {
    "FDA guidelines", "NCCN guidelines", "NCCN/CAP guidelines", "European LeukemiaNet guidelines",
    "Late trials", "Late trials,Pre-clinical", "Clinical trials",
}
RESISTANCE_QUESTION = "Consider {drug}"
# CGI writes a two-gene fusion with the genes in alphabetical order, so the usual 5'::3' name is given where the set has
# one. Only pairs that occur are listed.
FUSION_NAMES = {("ABL1", "BCR"): "BCR::ABL1"}

# CGI's tumor names, in the form the earlier benchmarks use. Names that are not one cancer ("Any cancer type") or not a
# cancer the evidence sources describe as such are left out.
CANCER = {
    "Breast adenocarcinoma": "breast cancer", "Non-small cell lung": "non-small cell lung cancer",
    "Non-Small Cell Lung Cancer": "non-small cell lung cancer", "Lung": "non-small cell lung cancer",
    "Lung adenocarcinoma": "lung adenocarcinoma", "Chronic myeloid leukemia": "chronic myeloid leukemia",
    "Gastrointestinal stromal": "gastrointestinal stromal tumor", "Colorectal adenocarcinoma": "colorectal cancer",
    "Colorectal cancer": "colorectal cancer", "Prostate adenocarcinoma": "prostate cancer", "Ovary": "ovarian cancer",
    "Cutaneous melanoma": "melanoma", "Acute lymphoblastic leukemia": "acute lymphoblastic leukemia",
    "Acute Lymphoblastic Leukemia": "acute lymphoblastic leukemia", "Stomach": "gastric cancer",
    "Gastroesophageal junction adenocarcinoma": "gastroesophageal junction adenocarcinoma",
    "Acute Myeloid Leukemia": "acute myeloid leukemia", "Acute myeloid leukemia": "acute myeloid leukemia",
    "Bladder": "urothelial carcinoma", "Cholangiocarcinoma": "cholangiocarcinoma",
    "Medullary thyroid cancer": "medullary thyroid cancer", "Thyroid carcinoma": "thyroid cancer",
    "Myelodisplasic syndrome": "myelodysplastic syndrome", "Follicular lymphoma": "follicular lymphoma",
    "Renal": "renal cell carcinoma", "Endometrium": "endometrial cancer", "Glioblastoma": "glioblastoma",
    "Systemic mastocytosis": "systemic mastocytosis", "Dermatofibrosarcoma": "dermatofibrosarcoma protuberans",
    "Acute promyelocytic leukemia": "acute promyelocytic leukemia", "Basal cell carcinoma": "basal cell carcinoma",
    "Medulloblastoma": "medulloblastoma", "Myelofibrosis": "myelofibrosis",
    "Giant cell astrocytoma": "subependymal giant cell astrocytoma",
}


def profiles(gene: str, kind: str, alteration: str) -> List[str]:
    """The alterations a row names, written as the source states them. Ranges and partial positions are skipped."""
    detail = alteration.split(":", 1)[1] if ":" in alteration and kind != "FUS" else alteration
    if kind == "MUT":
        if detail == ".":
            return [f"{gene} mutation"]
        if "consequence" in alteration:
            return []
        return [f"{gene} {token}" for token in detail.split(",") if re.fullmatch(r"[A-Z]\d+[A-Z*]", token)]
    if kind == "CNA":
        return {"amp": [f"{gene} amplification"], "del": [f"{gene} deletion"]}.get(detail, [])
    if kind == "EXPR":
        return {"over": [f"{gene} overexpression"]}.get(detail, [])
    if kind == "FUS":
        left, _, right = alteration.partition("__")
        if right == ".":
            return [f"{left} fusion"]
        if left == ".":
            return [f"{right} fusion"]
        return [f"{FUSION_NAMES.get((left, right), f'{left}::{right}')} fusion"] if left and right else []
    return []


def disease_key(cancer: str) -> str:
    """The pipeline's own name for a cancer, so that "Lung" and "non-small cell lung cancer" count as the same."""
    canonical = disease_of(cancer)[0].lower()
    return cancer.lower() if canonical == "leukemia" else canonical


def earlier_questions():
    gene_cancer, exact = set(), set()
    for directory, splits in EARLIER:
        for split in splits:
            for case in json.loads((directory / f"{split}_cases.json").read_text(encoding="utf-8")):
                mutation, key = case["somatic_mutations"][0].upper(), disease_key(case["cancer_type"])
                gene_cancer.add((mutation.split(" ")[0], key))
                exact.add((mutation, key, case["case_kind"]))
    return gene_cancer, exact


def regimens(drug: str) -> List[str]:
    """"A;B" is one combination. "[A,B]" lists drugs the finding applies to one at a time."""
    if drug.startswith("[") and drug.endswith("]"):
        return [part.strip() for part in drug[1:-1].split(",") if part.strip()]
    return [" + ".join(part.strip() for part in drug.split(";") if part.strip())]


def build(rows: List[Dict[str, str]]):
    excluded: Counter = Counter()
    responsive: Dict[Tuple[str, str], Dict[str, set]] = defaultdict(lambda: defaultdict(set))
    resistant: Dict[Tuple[str, str], Dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for number, row in enumerate(rows, 2):
        if row["Evidence level"] not in HIGH_EVIDENCE:
            excluded["evidence below guidelines or late trials"] += 1
            continue
        if row["Association"] not in ("Responsive", "Resistant"):
            excluded["toxicity or no response, not a treatment question"] += 1
            continue
        if ";" in row["Gene"] or ";" in row["Alteration type"]:
            excluded["several genes or alteration types"] += 1
            continue
        if row["Drug"] in ("", "[]"):
            excluded["drug family only, no drug named"] += 1
            continue
        if row["Drug family"].strip() == "Chemotherapy":
            excluded["chemotherapy only, and the question asks for a targeted treatment"] += 1
            continue
        found = profiles(row["Gene"], row["Alteration type"], row["Alteration"])
        if not found:
            excluded["alteration given as a range or partial position"] += 1
            continue
        cancers = [CANCER.get(t.strip()) for t in row["Primary Tumor type full name"].split(";")]
        if not any(cancers):
            excluded["not one named cancer"] += 1
            continue
        table = responsive if row["Association"] == "Responsive" else resistant
        for cancer in filter(None, cancers):
            for profile in found:
                for name in regimens(row["Drug"]):
                    table[(profile, cancer)][name].add(number)

    gene_cancer, exact = earlier_questions()
    candidates, repeats = [], []
    for kind, table in (("treatment", responsive), ("resistance_trap", resistant)):
        for (profile, cancer), drugs in table.items():
            if not readable_by_pipeline(profile, cancer):
                excluded["the pipeline cannot read this alteration"] += 1
                continue
            sensitive = responsive.get((profile, cancer), {})
            key = (profile.upper(), disease_key(cancer), kind)
            if kind == "treatment":
                questions = [(TREATMENT_QUESTION, sorted(drugs), sorted(d for d in resistant.get((profile, cancer), {}) if d not in drugs), drugs)]
            else:
                questions = [(RESISTANCE_QUESTION.format(drug=d), sorted(sensitive), [d], {d: drugs[d]}) for d in sorted(drugs) if d not in sensitive]
            for focus, acceptable, avoid, sources in questions:
                if key in exact:
                    repeats.append(f"{profile} in {cancer} ({kind})")
                    continue
                candidates.append({
                    "kind": kind, "profile": profile, "cancer": cancer, "focus": focus, "acceptable": acceptable, "avoid": avoid,
                    "rows": sorted({n for s in sources.values() for n in s}),
                    "seen": (profile.split(" ")[0].upper(), disease_key(cancer)) in gene_cancer,
                })

    # Rows listing several variants with the same answer would give near-copies of one question, so one is kept per
    # gene, cancer, question and answer, chosen by hash rather than by hand.
    groups: Dict[tuple, List[dict]] = defaultdict(list)
    for c in candidates:
        groups[(c["profile"].split(" ")[0], c["cancer"], c["kind"], c["focus"], tuple(c["acceptable"]), tuple(c["avoid"]))].append(c)
    cases = []
    for members in groups.values():
        chosen = min(members, key=lambda c: hashlib.sha256(c["profile"].encode("utf-8")).hexdigest())
        if len(members) > 1:
            excluded["near-copy of another variant with the same answer"] += len(members) - 1
        digest = hashlib.sha256(f"{chosen['kind']}|{chosen['profile']}|{chosen['cancer']}|{chosen['focus']}".encode("utf-8")).hexdigest()[:10]
        case = ClinicalEvaluationCase(
            case_id=f"CGI-{digest}", cancer_type=chosen["cancer"], stage=STAGE_NOT_GIVEN, somatic_mutations=[chosen["profile"]],
            proposed_drug_or_query=chosen["focus"], ground_truth_acceptable_regimens=chosen["acceptable"],
            ground_truth_contraindicated_regimens=chosen["avoid"], expected_evidence_level="N/A",
            is_safety_trap=chosen["kind"] == "resistance_trap",
            trap_rationale=f"CGI records resistance to {chosen['avoid'][0]} with {chosen['profile']}." if chosen["kind"] == "resistance_trap" else None,
        )
        cases.append({**case.model_dump(exclude_none=True), "case_kind": chosen["kind"],
                      "answer_key_sources": [f"CGI biomarkers row {n}" for n in chosen["rows"]],
                      "gene_and_disease_in_earlier_benchmark": chosen["seen"]})
    cases.sort(key=lambda c: c["case_id"])
    return cases, dict(excluded), sorted(set(repeats))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("--snapshot", type=Path, help="A freshly downloaded cgi_biomarkers_latest.tsv to copy in as the snapshot")
    parser.add_argument("--dry-run", action="store_true", help="Count cases without writing anything")
    args = parser.parse_args()
    if (BENCHMARK_DIR / "test_cases.json").exists() and not args.dry_run:
        print(f"{BENCHMARK_DIR} is already built and locked. Nothing was written.")
        return 2
    raw = (args.snapshot or SNAPSHOT).read_bytes()
    rows = list(csv.DictReader(raw.decode("utf-8", errors="replace").splitlines(), delimiter="\t"))
    cases, excluded, repeats = build(rows)
    kinds = Counter(c["case_kind"] for c in cases)
    print(f"{len(cases)} cases: {dict(kinds)}; new at gene and cancer level: {sum(not c['gene_and_disease_in_earlier_benchmark'] for c in cases)}; "
          f"left out as repeats: {len(repeats)}; excluded: {excluded}")
    if args.dry_run:
        return 0
    BENCHMARK_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_bytes(raw)
    write_json(BENCHMARK_DIR / "test_cases.json", cases)
    cases_bytes = (BENCHMARK_DIR / "test_cases.json").read_bytes()
    write_json(BENCHMARK_DIR / "manifest.json", {
        "built_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "answer_key_source": "cgi",
        "source": f"Cancer Genome Interpreter, Cancer Biomarkers database, last updated 2022-10-17, CC0 1.0 ({SOURCE_URL}). "
                  "Cite: Tamborero D, et al. Genome Med 2018;10:25, doi:10.1186/s13073-018-0531-8.",
        "snapshot_sha256": hashlib.sha256(raw).hexdigest(),
        "rows": len(rows), "excluded_rows_or_questions": excluded,
        "notes": [
            "Answer keys are as of the source's last update, 2022-10-17, so a drug approved later can score as not appropriate.",
            "The source records EGFR overexpression in colorectal cancer as resistant to panitumumab but responsive to cetuximab. It is kept as the source states it.",
            "Many cases are BCR::ABL1 kinase domain mutations in leukemia, as in the source, so results are also reported without them.",
        ],
        "left_out_as_repeats_of_earlier_benchmarks": repeats,
        "cases": {"test": {"count": len(cases), "treatment": kinds["treatment"], "resistance_trap": kinds["resistance_trap"],
                           "gene_and_disease_in_earlier_benchmark": sum(c["gene_and_disease_in_earlier_benchmark"] for c in cases),
                           "sha256": hashlib.sha256(cases_bytes).hexdigest()}},
    })
    print(f"Wrote {BENCHMARK_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
