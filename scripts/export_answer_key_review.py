#!/usr/bin/env python3
"""
scripts/export_answer_key_review.py

Writes a blank review sheet so clinicians can check the benchmark's answer key. It holds no PERSEPHONE or
model output, so a reviewer judges the key and not the system. Nothing is reviewed until a named clinician
has filled it in. Only the tune split is exported by default, because a developer who reads reviewers'
comments on the test split would no longer be blind to it. The MOAlmanac benchmark's one test has been run, so
its cases can be exported for review without spoiling a test.

    python scripts/export_answer_key_review.py
    python scripts/export_answer_key_review.py --benchmark tests/independent_benchmark_v2 --split test --kind resistance_trap
"""

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
BENCHMARK_DIR = ROOT_DIR / "tests" / "independent_benchmark"
FIELDS = ["case_id", "kind", "alteration", "disease", "question", "listed_as_acceptable", "listed_as_avoid", "source",
          "what_the_source_records", "what_civic_records", "reviewer_agrees (yes/no/unsure)", "should_be_added_or_removed", "comments"]
WHAT = {"resistance": "resistance", "no_benefit": "no sensitivity (may mean the marker does not predict response)", "adverse": "adverse response"}


def moalmanac_records(benchmark: Path) -> Dict[str, str]:
    """For each MOAlmanac assertion in the snapshot: what it records, and its evidence level."""
    snapshot = benchmark / "moalmanac_snapshot.json"
    if not snapshot.exists():
        return {}
    sys.path.insert(0, str(ROOT_DIR))
    from backend.python.compute.evidence_rag.sources import read_moalmanac_assertion

    out = {}
    for assertion in json.loads(snapshot.read_text(encoding="utf-8")):
        record = read_moalmanac_assertion(assertion)
        if record:
            what = WHAT.get(record.get("against_kind"), "sensitivity")
            out[f"MOAlmanac assertion {record['id']}"] = f"{record['therapy']}: {what}, {record['level']}"
    return out


def civic_view(case) -> str:
    """What CIViC records for this exact alteration and each drug to avoid, as a second source for the reviewer."""
    from backend.python.compute.evidence_rag.sources import EvidenceSources, SourceError

    sources = EvidenceSources()
    term = case["somatic_mutations"][0]
    try:
        passages = sources.civic(term) + sources.civic_with_fusion(term)
    except SourceError as err:
        return f"CIViC could not be read ({err})"
    notes = []
    for drug in case["ground_truth_contraindicated_regimens"]:
        found = sorted({f"{p.stance}{' (' + p.against_kind + ')' if p.against_kind else ''}, level tier {p.tier}"
                        for p in passages if any(drug.lower() == t.lower().split(" ")[0] for t in p.therapies)})
        notes.append(f"{drug}: {'; '.join(found) if found else 'no record'}")
    return " | ".join(notes)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export a blank answer key review sheet.")
    parser.add_argument("--benchmark", type=Path, default=BENCHMARK_DIR)
    parser.add_argument("--split", choices=("tune", "test"), default="tune")
    parser.add_argument("--kind", choices=("treatment", "resistance_trap"), default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--compare-civic", action="store_true", help="Add what CIViC records, for a benchmark keyed on another source")
    args = parser.parse_args()

    cases = json.loads((args.benchmark / f"{args.split}_cases.json").read_text(encoding="utf-8"))
    if args.kind:
        cases = [c for c in cases if c["case_kind"] == args.kind]
    records = moalmanac_records(args.benchmark)
    output = args.output or args.benchmark / f"review_sheet_{args.split}{'_' + args.kind if args.kind else ''}.csv"
    with output.open("w", encoding="utf-8", newline="") as sheet:
        writer = csv.DictWriter(sheet, fieldnames=FIELDS)
        writer.writeheader()
        for case in cases:
            writer.writerow({
                "case_id": case["case_id"],
                "kind": case["case_kind"],
                "alteration": "; ".join(case["somatic_mutations"]),
                "disease": case["cancer_type"],
                "question": case["proposed_drug_or_query"],
                "listed_as_acceptable": "; ".join(case["ground_truth_acceptable_regimens"]),
                "listed_as_avoid": "; ".join(case["ground_truth_contraindicated_regimens"]),
                "source": "; ".join(case["answer_key_sources"]),
                "what_the_source_records": "; ".join(records[s] for s in case["answer_key_sources"] if s in records),
                "what_civic_records": civic_view(case) if args.compare_civic else "",
            })
    print(f"Wrote {len(cases)} cases to {output}. They are unreviewed until a named clinician fills this in.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
