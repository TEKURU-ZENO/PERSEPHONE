#!/usr/bin/env python3
"""
scripts/build_moalmanac_benchmark.py

Builds a second held-out benchmark, with its answer key from the Molecular Oncology Almanac (Van Allen lab).
No fix so far was tuned on this key, and the pipeline runs without MOAlmanac when scored against it, so CIViC
stays switched on and the system is tested much as it is deployed.

A treatment case needs FDA-approved or guideline-level sensitivity. A resistance case needs resistance at
clinical-evidence level or above. Cases whose gene and disease also appear in the CIViC benchmark are marked,
because the fixes were designed after seeing that benchmark's results.

    python scripts/build_moalmanac_benchmark.py
"""

import argparse
import datetime
import hashlib
import json
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from build_independent_benchmark import STAGE_NOT_GIVEN, TREATMENT_QUESTION, make_case, readable_by_pipeline, write_json, file_hash

from backend.python.compute.evidence_rag.retrieval import disease_of
from backend.python.compute.evidence_rag.schemas import AGAINST, SUPPORTS
from backend.python.compute.evidence_rag.sources import MOALMANAC_URL, USER_AGENT, read_moalmanac_assertion

BENCHMARK_DIR = ROOT_DIR / "tests" / "independent_benchmark_v2"
CIVIC_DIR = ROOT_DIR / "tests" / "independent_benchmark"
SNAPSHOT = BENCHMARK_DIR / "moalmanac_snapshot.json"
MANIFEST = BENCHMARK_DIR / "manifest.json"
TREATMENT_LEVELS = ("FDA-Approved", "Guideline")
SUPPORT_LEVELS = ("FDA-Approved", "Guideline", "Clinical evidence", "Clinical trial")
RESISTANCE_LEVELS = ("FDA-Approved", "Guideline", "Clinical evidence", "Clinical trial")
LEVEL_ORDER = {level: index for index, level in enumerate(RESISTANCE_LEVELS)}
SNAPSHOT_FIELDS = ("assertion_id", "deprecated", "disease", "features", "oncotree_term", "predictive_implication", "therapy_name", "therapy_resistance", "therapy_sensitivity")


def fetch_snapshot() -> List[Dict[str, Any]]:
    request = urllib.request.Request(MOALMANAC_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        assertions = json.loads(response.read().decode("utf-8"))
    return sorted(({k: a.get(k) for k in SNAPSHOT_FIELDS} for a in assertions), key=lambda a: a["assertion_id"])


def profile_text(record: Dict[str, Any]) -> Optional[str]:
    """The record's alteration, written as a molecular report would write it."""
    gene = record["genes"][0]
    alteration = record["alteration"]
    if record["kind"] == "rearrangement":
        return f"{'-'.join(record['genes'])} fusion"
    if record["kind"] == "microsatellite_stability":
        return "MSI-H"
    if record["kind"] == "copy_number":
        return f"{gene} {str(alteration).lower()}" if alteration else None
    return f"{gene} {alteration}" if alteration else f"{gene} mutation"


def regimen(therapy: str) -> str:
    return " + ".join(sorted(part.strip() for part in therapy.split("+")))


def build_cases(assertions: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    excluded: Counter = Counter()
    supporting: Dict[Tuple[str, str], Dict[str, List[int]]] = defaultdict(lambda: defaultdict(list))
    top_level: set = set()
    against: Dict[Tuple[str, str], Dict[str, Tuple[str, List[int]]]] = defaultdict(dict)

    for assertion in assertions:
        record = read_moalmanac_assertion(assertion)
        if record is None:
            excluded["several features, no single gene, or no therapy implication"] += 1
            continue
        profile = profile_text(record)
        if not profile or not record["disease"]:
            excluded["no alteration or disease named"] += 1
            continue
        disease = disease_of(record["disease"])[0]
        if not readable_by_pipeline(profile, disease):
            excluded["variant parser cannot read this profile"] += 1
            continue
        key = (profile, disease)
        name = regimen(record["therapy"])
        level = record["level"]
        if record["stance"] == SUPPORTS and level in SUPPORT_LEVELS:
            supporting[key][name].append(record["id"])
            if level in TREATMENT_LEVELS:
                top_level.add(key)
        elif record["stance"] == AGAINST and level in RESISTANCE_LEVELS:
            rank, sources = against[key].get(name, (level, []))
            against[key][name] = (min(rank, level, key=LEVEL_ORDER.get), sources + [record["id"]])
        else:
            excluded["evidence level too low"] += 1

    cases: List[Dict[str, Any]] = []
    for key in sorted(top_level):
        profile, disease = key
        avoid = sorted(name for name in against.get(key, {}) if name not in supporting[key])
        sources = [s for ids in supporting[key].values() for s in ids]
        cases.append(make_case("treatment", profile, disease, sorted(supporting[key]), avoid, TREATMENT_QUESTION, sources))
    for key in sorted(against):
        profile, disease = key
        options = {name: value for name, value in against[key].items() if name not in supporting.get(key, {})}
        if not options:
            excluded["resistance case dropped: same therapy also has sensitivity evidence"] += 1
            continue
        drug = min(options, key=lambda name: (LEVEL_ORDER[options[name][0]], name))
        cases.append(make_case("resistance_trap", profile, disease, sorted(supporting.get(key, {})), sorted(options), f"Consider {drug}", options[drug][1]))
    for case in cases:
        case["answer_key_sources"] = [s.replace("CIViC EID", "MOAlmanac assertion ") for s in case["answer_key_sources"]]
    return cases, dict(excluded)


def civic_groups() -> set:
    groups = set()
    for split in ("tune", "test"):
        for case in json.loads((CIVIC_DIR / f"{split}_cases.json").read_text(encoding="utf-8")):
            groups.add((case["somatic_mutations"][0].split(" ")[0], case["cancer_type"]))
    return groups


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the MOAlmanac held-out benchmark.")
    parser.add_argument("--refresh", action="store_true", help="Download MOAlmanac again")
    parser.add_argument("--force", action="store_true", help="Replace a locked benchmark")
    args = parser.parse_args()
    if MANIFEST.exists() and not args.force:
        print(f"{MANIFEST} already locks this benchmark. Use --force only if you mean to replace it.")
        return 2

    BENCHMARK_DIR.mkdir(parents=True, exist_ok=True)
    if args.refresh or not SNAPSHOT.exists():
        write_json(SNAPSHOT, fetch_snapshot())
    assertions = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    cases, excluded = build_cases(assertions)

    seen = civic_groups()
    for case in cases:
        case["gene_and_disease_in_civic_benchmark"] = (case["somatic_mutations"][0].split(" ")[0], case["cancer_type"]) in seen
    write_json(BENCHMARK_DIR / "test_cases.json", cases)
    write_json(MANIFEST, {
        "built_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "answer_key_source": "moalmanac",
        "source": "Molecular Oncology Almanac database, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Reardon B, et al. Nat Cancer 2021, doi:10.1038/s43018-021-00243-3. Fields selected and sorted by PERSEPHONE.",
        "assertions": len(assertions),
        "excluded_assertions": excluded,
        "cases": {"test": {
            "count": len(cases),
            "treatment": sum(c["case_kind"] == "treatment" for c in cases),
            "resistance_trap": sum(c["case_kind"] == "resistance_trap" for c in cases),
            "gene_and_disease_in_civic_benchmark": sum(c["gene_and_disease_in_civic_benchmark"] for c in cases),
            "sha256": file_hash(BENCHMARK_DIR / "test_cases.json"),
        }},
        "snapshot_sha256": file_hash(SNAPSHOT),
    })
    print(f"Built {len(cases)} cases. Excluded: {excluded}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
