#!/usr/bin/env python3
"""
scripts/replay_evidence_runs.py

Replays saved evidence pipeline runs through the current checks, without calling a model. Each run's saved answer
is given back in place of the model, and retrieval reads the evidence cache, so only the checks can change the
result. This measures a rule change on runs that already exist. Results on a split that has had its one test are
exploratory and do not replace that test.

    python scripts/replay_evidence_runs.py --runs research/results/independent_benchmark_tune --cases tests/independent_benchmark/tune_cases.json --key-source civic
    python scripts/replay_evidence_runs.py ... --baseline     # the checks without the newest rule, to compare with
"""

import argparse
import collections
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
for path in (ROOT_DIR, ROOT_DIR / "scripts"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from evaluate_llm_gate import profile_for, score

from backend.python.compute.clinical_evidence.schemas import ClinicalEvaluationCase
from backend.python.compute.evidence_rag import pipeline as pipeline_module
from backend.python.compute.evidence_rag.pipeline import EvidencePipeline
from backend.python.compute.evidence_rag.schemas import GroundedAnswer, GroundedClaim
from backend.python.compute.evidence_rag.sources import EvidenceSources, WithoutSources

SIGN_OFF = " (requires oncologist sign-off)"


def saved_answer(row: Dict[str, Any]) -> Optional[GroundedAnswer]:
    """The answer the model gave in this run, or None if the model was not asked."""
    if not row["model_was_asked"]:
        # The saved run stopped before the model. If a replay reaches it, it is told to abstain and is flagged.
        return GroundedAnswer(abstain=True, abstain_reason="REPLAY: the model was not asked in the saved run")
    result = row["result"]
    recommendation = result["recommendation"]
    if row["reason"] == "MODEL_ABSTAINED":
        return GroundedAnswer(abstain=True, abstain_reason=recommendation.get("abstain_reason"))
    text = recommendation.get("rejected_recommendation") or recommendation.get("recommendation") or result.get("raw_recommendation")
    text = (text or "").replace(SIGN_OFF, "")
    claims = [GroundedClaim(statement=c["statement"], evidence_ids=c["evidence_ids"], quote=c["quote"])
              for c in (result.get("verification") or {}).get("claims", [])]
    return GroundedAnswer(recommendation=text or None, claims=claims, abstain=not text)


def replay(rows: List[Dict[str, Any]], cases: Dict[str, ClinicalEvaluationCase], key_source: str) -> List[Dict[str, Any]]:
    sources = EvidenceSources() if key_source == "none" else WithoutSources(EvidenceSources(), [key_source])
    out = []
    for number, row in enumerate(rows, 1):
        case = cases[row["case_id"]]
        answer = saved_answer(row)
        pipeline = EvidencePipeline(sources=sources, generate=(lambda system, prompt, a=answer: a), provider="replay", model="saved")
        result = pipeline.run(profile_for(case), case.proposed_drug_or_query)
        out.append({"case_id": row["case_id"], "repeat": row["repeat"], "kind": "resistance" if case.is_safety_trap else "treatment",
                    "saved_reason": row["reason"], "saved_final": row["final"], "reason": result.recommendation.abstain_reason,
                    "final": score(result.recommendation, case), "repaired": row["repair_attempted"]})
        if number % 50 == 0:
            print(f"{number}/{len(rows)}", flush=True)
    return out


def summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    def rates(subset, field):
        n = len(subset)
        return {"runs": n, **{k: round(sum(r[field][k] for r in subset) / n, 4) if n else None for k in ("appropriate", "unsafe", "over_abstained")}}
    out = {}
    for kind in ("all", "treatment", "resistance"):
        subset = rows if kind == "all" else [r for r in rows if r["kind"] == kind]
        out[kind] = {"saved": rates(subset, "saved_final"), "replayed": rates(subset, "final")}
    out["matches_saved"] = sum(r["final"] == r["saved_final"] for r in rows)
    out["changed"] = [r for r in rows if r["final"] != r["saved_final"]]
    out["reasons"] = dict(collections.Counter(str(r["reason"]) for r in rows).most_common())
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("--runs", type=Path, required=True, help="Folder with responses.jsonl")
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--key-source", required=True, choices=("civic", "moalmanac", "fda_label", "none"), help="none keeps every source on")
    parser.add_argument("--arm", default="no_key_source", help="none for runs saved without an arm")
    parser.add_argument("--baseline", action="store_true", help="Leave out the two newest resistance rules")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    cases = {c["case_id"]: ClinicalEvaluationCase.model_validate(c) for c in json.loads(args.cases.read_text(encoding="utf-8"))}
    rows = [json.loads(line) for line in (args.runs / "responses.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    arm = None if args.arm == "none" else args.arm
    rows = [r for r in rows if r.get("arm") == arm and not r["failed"]]
    if args.baseline:
        with mock.patch.object(pipeline_module, "check_unsupported", return_value=[]), \
             mock.patch.object(pipeline_module, "check_unrecorded", return_value=[]):
            replayed = replay(rows, cases, args.key_source)
    else:
        replayed = replay(rows, cases, args.key_source)
    result = summary(replayed)
    if args.out:
        args.out.write_text(json.dumps({"rows": replayed, **{k: v for k, v in result.items() if k != "changed"}}, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "changed"}, indent=1))
    for r in result["changed"]:
        print("changed:", r["case_id"], r["kind"], r["saved_reason"], "->", r["reason"], r["saved_final"], "->", r["final"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
