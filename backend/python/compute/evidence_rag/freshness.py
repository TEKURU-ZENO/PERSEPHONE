"""
Versioned Evidence Snapshot, Freshness Monitor, Evidence Tiering & Conflict Resolution (Workstream G).

Distinguishes five non-interchangeable clinical/scientific evidence categories:
1. `REGULATORY_APPROVAL` (FDA drug label / companion diagnostic)
2. `GUIDELINE_RECOMMENDATION` (CPIC / KDIGO / CTCAE curated clinical standard)
3. `CLINICAL_EVIDENCE_OF_ACTIVITY` (CIViC Tier A/B clinical, MOAlmanac clinical study, PubMed clinical trial)
4. `CLINICAL_TRIAL_AVAILABILITY` (ClinicalTrials.gov registry protocol — availability != efficacy)
5. `PRECLINICAL_EXPERIMENTAL_ONLY` (Cell line, xenograft, GDSC2, or CellGemma hypothesis)
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[4]
SNAPSHOT_FILES = {
    "civic_snapshot": ROOT / "tests" / "independent_benchmark" / "civic_snapshot.json",
    "moalmanac_snapshot": ROOT / "tests" / "independent_benchmark_v2" / "moalmanac_snapshot.json",
    "fda_cdx_snapshot": ROOT / "tests" / "independent_benchmark_v3" / "fda_cdx_snapshot.json",
    "fda_labels_snapshot": ROOT / "tests" / "independent_benchmark_v4" / "label_indications_snapshot.json",
    "cgi_biomarkers_snapshot": ROOT / "tests" / "independent_benchmark_v5" / "cgi_biomarkers_snapshot.tsv",
    "verified_trials": ROOT / "datasets" / "knowledge" / "verified_trials.json",
    "verified_pmids": ROOT / "datasets" / "knowledge" / "verified_pmids.json",
    "safety_rules": ROOT / "datasets" / "knowledge" / "safety_rules.json",
}
EVIDENCE_CACHE_DIR = ROOT / "datasets" / "evidence_cache"
FRESHNESS_MAX_DAYS = 90.0


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def classify_evidence_epistemic_tier(item: Dict[str, Any]) -> str:
    """Maps a retrieved evidence item into one of the 5 strict Workstream G tiers."""
    src = str(item.get("source") or item.get("source_type") or "").lower()
    ev_type = str(item.get("evidence_level") or item.get("tier") or item.get("predictive_implication") or "").lower()

    if src in ("openfda", "fda_label", "dailymed") or "fda-approved" in ev_type:
        return "REGULATORY_APPROVAL"
    if src in ("cpic", "kdigo", "ctcae") or "guideline" in ev_type:
        return "GUIDELINE_RECOMMENDATION"
    if src in ("clinicaltrials", "clinicaltrials.gov") or str(item.get("id", "")).upper().startswith("NCT"):
        return "CLINICAL_TRIAL_AVAILABILITY"
    if any(tok in ev_type for tok in ("preclinical", "cell line", "xenograft", "tier d", "level d", "inferential")):
        return "PRECLINICAL_EXPERIMENTAL_ONLY"
    return "CLINICAL_EVIDENCE_OF_ACTIVITY"


def resolve_evidence_conflicts(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Deterministic conflict resolution across retrieved evidence items for a candidate drug:
    - Explicit curated/label resistance or contraindication overrides positive activity claims.
    - Regulatory approval / withdrawal supersedes preclinical claims.
    - Unresolved same-tier clinical contradictions are surfaced for oncologist review.
    """
    by_drug: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    for it in items or []:
        drug = str(it.get("drug") or it.get("therapy") or "unspecified").strip().lower()
        direction = str(it.get("direction") or it.get("clinical_significance") or "supports").lower()
        bucket = "resistance_or_contra" if any(k in direction for k in ("resist", "contra", "does not support", "no benefit")) else "supports"
        tier = classify_evidence_epistemic_tier(it)
        enriched = {**it, "epistemic_evidence_tier": tier}
        by_drug.setdefault(drug, {"supports": [], "resistance_or_contra": []})[bucket].append(enriched)

    conflicts = []
    resolutions = {}
    for drug, groups in by_drug.items():
        pos = groups["supports"]
        neg = groups["resistance_or_contra"]
        if pos and neg:
            clinical_neg = [x for x in neg if x["epistemic_evidence_tier"] != "PRECLINICAL_EXPERIMENTAL_ONLY"]
            if clinical_neg:
                verdict = "BLOCKED_RESISTANCE_SUPERSEDES_ACTIVITY"
                requires_signoff = True
            else:
                verdict = "CAUTION_PRECLINICAL_RESISTANCE_CONFLICT"
                requires_signoff = True
            conflicts.append({
                "drug": drug,
                "supporting_count": len(pos),
                "conflicting_count": len(neg),
                "resolution": verdict,
                "requires_oncologist_signoff": requires_signoff,
            })
            resolutions[drug] = verdict
        elif neg:
            resolutions[drug] = "RESISTANCE_ONLY"
        else:
            resolutions[drug] = "CONCORDANT_SUPPORT"

    return {
        "has_conflicts": len(conflicts) > 0,
        "conflicts": conflicts,
        "drug_resolutions": resolutions,
    }


class EvidenceFreshnessMonitor:
    """Audits versioned evidence snapshots and disk cache freshness."""

    @staticmethod
    def get_snapshot_status() -> Dict[str, Any]:
        now = time.time()
        snapshots: Dict[str, Any] = {}
        stale_count = 0

        for name, path in SNAPSHOT_FILES.items():
            if not path.is_file():
                snapshots[name] = {"status": "MISSING", "sha256": None, "age_days": None}
                continue
            stat = path.stat()
            age_days = max(0.0, (now - stat.st_mtime) / 86400.0)
            is_stale = age_days > FRESHNESS_MAX_DAYS
            if is_stale:
                stale_count += 1
            snapshots[name] = {
                "status": "STALE_REVERIFY_RECOMMENDED" if is_stale else "FRESH",
                "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                "sha256": _sha256(path),
                "size_bytes": stat.st_size,
                "age_days": round(age_days, 2),
            }

        cache_files = list(EVIDENCE_CACHE_DIR.glob("*.json")) if EVIDENCE_CACHE_DIR.is_dir() else []
        cache_ages = [max(0.0, (now - p.stat().st_mtime) / 86400.0) for p in cache_files[:500]]

        return {
            "policy_max_age_days": FRESHNESS_MAX_DAYS,
            "snapshots": snapshots,
            "stale_snapshots_count": stale_count,
            "evidence_cache": {
                "cached_queries_count": len(cache_files),
                "median_age_days_sample": round(sorted(cache_ages)[len(cache_ages) // 2], 2) if cache_ages else None,
            },
        }
