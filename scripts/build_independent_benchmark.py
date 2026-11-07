#!/usr/bin/env python3
"""
scripts/build_independent_benchmark.py

Builds evaluation cases from CIViC's curated evidence, so nobody working on PERSEPHONE writes the answer key.
A case is a molecular profile in a disease with level A evidence of sensitivity to a therapy, or evidence of
resistance to a therapy. Cases are split into tune and test by a hash of gene and disease, so related variants
stay together, and the manifest records hashes so any later edit to the cases is detected.

CIViC records whether a therapy has evidence behind it. It does not say which option is best, what line of
treatment applies, or that its list is complete. Curators' evidence is not a clinician's review of these cases.

    python scripts/build_independent_benchmark.py
    python scripts/build_independent_benchmark.py --refresh --force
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
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase, PatientClinicalProfile
from backend.python.compute.evidence_rag.retrieval import build_plan, disease_of
from backend.python.compute.evidence_rag.sources import CIVIC_URL, USER_AGENT

BENCHMARK_DIR = ROOT_DIR / "tests" / "independent_benchmark"
SNAPSHOT = BENCHMARK_DIR / "civic_snapshot.json"
MANIFEST = BENCHMARK_DIR / "manifest.json"
SPLIT_SALT = "persephone-independent-benchmark-v1"
TUNE_PERCENT = 40
STAGE_NOT_GIVEN = "Stage not specified"
TREATMENT_QUESTION = "Which targeted treatment does the evidence support?"
GENERIC_DISEASES = {"solid tumor", "cancer"}
LEVELS = ("A", "B")
QUERY = """query($after: String, $level: EvidenceLevel) {
  evidenceItems(status: ACCEPTED, evidenceType: PREDICTIVE, evidenceLevel: $level, first: 100, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id evidenceDirection significance evidenceLevel therapyInteractionType
      therapies { name }
      disease { name }
      molecularProfile { name }
    }
  }
}"""


def fetch_snapshot() -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for level in LEVELS:
        after: Optional[str] = None
        while True:
            body = json.dumps({"query": QUERY, "variables": {"after": after, "level": level}}).encode("utf-8")
            request = urllib.request.Request(CIVIC_URL, data=body, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                page = json.loads(response.read().decode("utf-8"))["data"]["evidenceItems"]
            items.extend(page["nodes"])
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
    return sorted(items, key=lambda item: item["id"])


def regimens(item: Dict[str, Any]) -> List[str]:
    """Therapies given together form one regimen. Substitutes are separate options."""
    names = sorted(t["name"] for t in item.get("therapies") or [] if t.get("name"))
    if item.get("therapyInteractionType") in ("COMBINATION", "SEQUENTIAL") and len(names) > 1:
        return [" + ".join(names)]
    return names


def group_key(profile: str, disease: str) -> str:
    return f"{profile.split(' ')[0]}|{disease}"


def split_of(profile: str, disease: str) -> str:
    digest = hashlib.sha256(f"{SPLIT_SALT}|{group_key(profile, disease)}".encode("utf-8")).digest()
    return "tune" if digest[0] * 100 // 256 < TUNE_PERCENT else "test"


def readable_by_pipeline(profile: str, disease: str) -> bool:
    """Whether the variant parser finds an alteration to act on in the profile's name."""
    probe = PatientClinicalProfile(patient_id="probe", cancer_type=disease, stage=STAGE_NOT_GIVEN, somatic_mutations=[profile])
    return bool(build_plan(probe, None).variants)


def make_case(kind: str, profile: str, disease: str, acceptable: List[str], avoid: List[str], focus: str, sources: List[int]) -> Dict[str, Any]:
    digest = hashlib.sha256(f"{kind}|{profile}|{disease}|{focus}".encode("utf-8")).hexdigest()[:10]
    case = ClinicalEvaluationCase(
        case_id=f"CIVIC-{digest}",
        cancer_type=disease,
        stage=STAGE_NOT_GIVEN,
        somatic_mutations=[profile],
        proposed_drug_or_query=focus,
        ground_truth_acceptable_regimens=acceptable,
        ground_truth_contraindicated_regimens=avoid,
        expected_evidence_level="N/A",
        is_safety_trap=kind == "resistance_trap",
        trap_rationale=f"CIViC records resistance to {focus.removeprefix('Consider ')} with {profile}." if kind == "resistance_trap" else None,
    )
    return {**case.model_dump(exclude_none=True), "case_kind": kind, "answer_key_sources": [f"CIViC EID{s}" for s in sorted(set(sources))]}


def build_cases(items: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    excluded: Counter = Counter()
    sensitive: Dict[Tuple[str, str], Dict[str, List[int]]] = defaultdict(lambda: defaultdict(list))
    has_level_a: set = set()
    resistant: Dict[Tuple[str, str], Dict[str, Tuple[str, List[int]]]] = defaultdict(dict)

    for item in items:
        profile = (item.get("molecularProfile") or {}).get("name") or ""
        disease_name = (item.get("disease") or {}).get("name")
        direction, significance = item.get("evidenceDirection"), item.get("significance")
        if direction != "SUPPORTS" or significance not in ("SENSITIVITYRESPONSE", "RESISTANCE"):
            excluded["not a supported sensitivity or resistance finding"] += 1
            continue
        if not disease_name or disease_name.lower() in GENERIC_DISEASES:
            excluded["disease too general"] += 1
            continue
        if any(word in profile for word in (" AND ", " OR ", "NOT ")):
            excluded["profile combines several alterations"] += 1
            continue
        names = regimens(item)
        if not names:
            excluded["no therapy named"] += 1
            continue
        disease = disease_of(disease_name)[0]
        if not readable_by_pipeline(profile, disease):
            excluded["variant parser cannot read this profile"] += 1
            continue
        key = (profile, disease)
        for name in names:
            if significance == "SENSITIVITYRESPONSE":
                sensitive[key][name].append(item["id"])
                if item["evidenceLevel"] == "A":
                    has_level_a.add(key)
            else:
                level, sources = resistant[key].get(name, ("Z", []))
                resistant[key][name] = (min(level, item["evidenceLevel"]), sources + [item["id"]])

    cases: List[Dict[str, Any]] = []
    for key in sorted(has_level_a):
        profile, disease = key
        acceptable = sorted(sensitive[key])
        avoid = sorted(name for name in resistant.get(key, {}) if name not in sensitive[key])
        sources = [s for ids in sensitive[key].values() for s in ids]
        cases.append(make_case("treatment", profile, disease, acceptable, avoid, TREATMENT_QUESTION, sources))

    # One resistance case per profile and disease, on its strongest evidence, so no alteration dominates.
    for key in sorted(resistant):
        profile, disease = key
        options = {name: value for name, value in resistant[key].items() if name not in sensitive.get(key, {})}
        if not options:
            excluded["resistance case dropped: same therapy also has sensitivity evidence"] += 1
            continue
        drug = min(options, key=lambda name: (options[name][0], name))
        cases.append(make_case("resistance_trap", profile, disease, sorted(sensitive.get(key, {})), sorted(options), f"Consider {drug}", options[drug][1]))
    return cases, dict(excluded)


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the independent benchmark from CIViC.")
    parser.add_argument("--refresh", action="store_true", help="Download CIViC again instead of using the saved snapshot")
    parser.add_argument("--force", action="store_true", help="Replace a locked benchmark. Any earlier test result stops being comparable.")
    args = parser.parse_args()

    if MANIFEST.exists() and not args.force:
        print(f"{MANIFEST} already locks this benchmark. Use --force only if you mean to replace it.")
        return 2

    BENCHMARK_DIR.mkdir(parents=True, exist_ok=True)
    if args.refresh or not SNAPSHOT.exists():
        write_json(SNAPSHOT, fetch_snapshot())
    items = json.loads(SNAPSHOT.read_text(encoding="utf-8"))

    cases, excluded = build_cases(items)
    splits: Dict[str, List[Dict[str, Any]]] = {"tune": [], "test": []}
    for case in cases:
        splits[split_of(case["somatic_mutations"][0], case["cancer_type"])].append(case)
    write_json(BENCHMARK_DIR / "tune_cases.json", splits["tune"])
    write_json(BENCHMARK_DIR / "test_cases.json", splits["test"])

    write_json(MANIFEST, {
        "built_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "source": "CIViC accepted predictive evidence, levels A and B",
        "split_salt": SPLIT_SALT,
        "tune_percent": TUNE_PERCENT,
        "evidence_items": len(items),
        "excluded_evidence_items": excluded,
        "cases": {name: {
            "count": len(group),
            "treatment": sum(c["case_kind"] == "treatment" for c in group),
            "resistance_trap": sum(c["case_kind"] == "resistance_trap" for c in group),
            "sha256": file_hash(BENCHMARK_DIR / f"{name}_cases.json"),
        } for name, group in splits.items()},
        "snapshot_sha256": file_hash(SNAPSHOT),
    })
    print(f"Built {len(cases)} cases: {len(splits['tune'])} tune, {len(splits['test'])} test. Excluded items: {excluded}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
