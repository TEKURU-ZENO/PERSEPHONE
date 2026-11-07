#!/usr/bin/env python3
"""
scripts/export_claim_support_sheet.py

Writes a blank sheet for a person to judge whether each cited source supports its claim. The entailment check
in evidence_rag/entailment.py is only as good as its agreement with such judgments, and none exist yet.

The sheet shows the claim and its source, and nothing PERSEPHONE or the entailment model concluded, so a reader
is not steered. Claims come from saved runs on the tune split and the developer cases, which are not used as
final tests. A claim's id is a hash of its text and source, so labels can be joined back later.

    python scripts/export_claim_support_sheet.py --count 120
"""

import argparse
import csv
import hashlib
import json
import random
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNS = [
    ROOT_DIR / "research" / "results" / "independent_benchmark_tune" / "responses.jsonl",
    ROOT_DIR / "research" / "results" / "evidence_dag_evaluation" / "responses.jsonl",
]
OUTPUT = ROOT_DIR / "research" / "review" / "claim_support_sheet.csv"
FIELDS = ["claim_id", "claim", "quote_given", "source_id", "source_title", "source_text",
          "source_supports_claim (yes/partly/no/unsure)", "reader", "comments"]
MAX_SOURCE_CHARS = 3000


def claim_id(statement: str, evidence_ids) -> str:
    return hashlib.sha256(json.dumps([statement, sorted(evidence_ids)]).encode("utf-8")).hexdigest()[:12]


def collect():
    claims = {}
    for path in RUNS:
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("arm") not in (None, "no_key_source"):
                continue
            evidence = {p["evidence_id"]: p for p in row["result"].get("evidence") or []}
            for claim in (row["result"].get("verification") or {}).get("claims", []):
                cited = [evidence[e] for e in claim["evidence_ids"] if e in evidence]
                if not cited:
                    continue
                key = claim_id(claim["statement"], claim["evidence_ids"])
                claims[key] = {
                    "claim_id": key, "claim": claim["statement"], "quote_given": claim["quote"],
                    "source_id": "; ".join(p["evidence_id"] for p in cited),
                    "source_title": " | ".join(p["title"] for p in cited),
                    "source_text": " | ".join(p["text"] for p in cited)[:MAX_SOURCE_CHARS],
                }
    return list(claims.values())


def main() -> int:
    parser = argparse.ArgumentParser(description="Export a blank claim support sheet.")
    parser.add_argument("--count", type=int, default=120)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()

    claims = sorted(collect(), key=lambda c: c["claim_id"])
    chosen = random.Random(args.seed).sample(claims, min(args.count, len(claims)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as sheet:
        writer = csv.DictWriter(sheet, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(chosen)
    print(f"Wrote {len(chosen)} of {len(claims)} distinct claims to {args.output}. Unlabelled until a named reader fills it in.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
