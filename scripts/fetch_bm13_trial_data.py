#!/usr/bin/env python3
"""
Fetches and freezes independent real-world clinical trial protocols and physician-annotated
patient-criterion-trial records for BM-13:
1. `ncbi/TrialGPT-Criterion-Annotations` (NIH/NLM NCBI, Jin et al. Nature Communications 2024):
   Three-physician consensus criterion & patient-trial annotations on real ClinicalTrials.gov protocols
   and TREC Clinical Trials de-identified patient summaries (ZERO PERSEPHONE involvement).
2. Live `ClinicalTrials.gov` v2 REST API (`https://clinicaltrials.gov/api/v2/studies/NCT...`)
   full protocol snapshots for all verified oncology trials in PERSEPHONE (`verified_trials.json`)
   plus oncology trials in the NIH/NCBI physician-annotated benchmark (>= 30 frozen real NCT protocols),
   with retrieval timestamps, raw eligibility text, and SHA-256 hashes.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
DATA_OUT = ROOT / "data" / "trial_benchmarks"
PREREG_PATH = ROOT / "research" / "preregistration" / "bm13_trial_matching.md"
VERIFIED_TRIALS_PATH = ROOT / "datasets" / "knowledge" / "verified_trials.json"
FROZEN_PROTOCOLS_OUT = ROOT / "research" / "evidence_extensions" / "bm13_trials" / "frozen_protocols.json"
PROVENANCE_MANIFEST_OUT = ROOT / "research" / "evidence_extensions" / "bm13_trials" / "trial_benchmark_manifest.json"
GUIDELINES_OUT = ROOT / "research" / "evidence_extensions" / "bm13_trials" / "ANNOTATION_GUIDELINES_AND_PROVENANCE.md"

ONCOLOGY_KEYWORDS = re.compile(
    r"\b(cancer|carcinoma|adenocarcinoma|melanoma|sarcoma|lymphoma|leukemia|leukaemia|"
    r"myeloma|glioblastoma|glioma|mesothelioma|neoplasm|tumor|tumour|oncolog|metastat|"
    r"nsclc|sclc|brca|egfr|kras|braf|her2|erbb2|alk|pik3ca|chemotherapy|immunotherapy)\b",
    re.IGNORECASE,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http_get_bytes(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "PERSEPHONE-Scientific-Audit",
            "Accept": "application/json, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_ctgov_study(nct_id: str) -> Dict[str, Any] | None:
    url = f"https://clinicaltrials.gov/api/v2/studies/{urllib.parse.quote(nct_id.strip())}"
    for attempt in range(3):
        try:
            raw_bytes = http_get_bytes(url, timeout=45)
            raw_sha = sha256_bytes(raw_bytes)
            payload = json.loads(raw_bytes.decode("utf-8"))
            proto = payload.get("protocolSection", {})
            ident = proto.get("identificationModule", {})
            status_mod = proto.get("statusModule", {})
            design_mod = proto.get("designModule", {})
            cond_mod = proto.get("conditionsModule", {})
            elig_mod = proto.get("eligibilityModule", {})
            arms_mod = proto.get("armsInterventionsModule", {})

            interventions = [
                f"{iv.get('type', 'DRUG')}: {iv.get('name', '')}"
                for iv in (arms_mod.get("interventions") or [])
                if iv.get("name")
            ]
            return {
                "nct_id": ident.get("nctId", nct_id),
                "retrieved_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "source_url": url,
                "raw_api_response_sha256": raw_sha,
                "brief_title": ident.get("briefTitle", ""),
                "official_title": ident.get("officialTitle") or ident.get("briefTitle", ""),
                "acronym": ident.get("acronym", ""),
                "overall_status": status_mod.get("overallStatus", ""),
                "last_update_post_date": (status_mod.get("lastUpdatePostDateStruct") or {}).get("date", ""),
                "study_type": design_mod.get("studyType", ""),
                "phases": design_mod.get("phases") or [],
                "conditions": cond_mod.get("conditions") or [],
                "interventions": interventions,
                "eligibility": {
                    "sex": elig_mod.get("sex", "ALL"),
                    "minimum_age": elig_mod.get("minimumAge", ""),
                    "maximum_age": elig_mod.get("maximumAge", ""),
                    "std_ages": elig_mod.get("stdAges") or [],
                    "healthy_volunteers": elig_mod.get("healthyVolunteers", False),
                    "eligibility_criteria_raw": elig_mod.get("eligibilityCriteria", ""),
                },
            }
        except Exception as exc:
            if attempt == 2:
                print(f"  [WARN] Could not fetch {nct_id}: {exc}")
                return None
            time.sleep(1.0 * (attempt + 1))
    return None


def main() -> int:
    DATA_OUT.mkdir(parents=True, exist_ok=True)
    prereg_sha = sha256_file(PREREG_PATH)

    print("[1/3] Downloading NIH/NCBI TrialGPT-Criterion-Annotations physician gold standard...")
    tree_bytes = http_get_bytes(
        "https://huggingface.co/api/datasets/ncbi/TrialGPT-Criterion-Annotations/tree/main?recursive=true"
    )
    tree = json.loads(tree_bytes.decode("utf-8"))
    pq_item = next(
        (it for it in tree if it.get("type") == "file" and it.get("path", "").endswith(".parquet")),
        None,
    )
    if pq_item is None:
        raise RuntimeError("Could not find parquet file in ncbi/TrialGPT-Criterion-Annotations")

    rel_path = pq_item["path"]
    exp_sha = (pq_item.get("lfs") or {}).get("oid")
    pq_dest = DATA_OUT / Path(rel_path).name
    if not pq_dest.is_file() or (exp_sha and sha256_file(pq_dest) != exp_sha):
        quoted = "/".join(urllib.parse.quote(s) for s in rel_path.split("/"))
        raw_pq = http_get_bytes(
            f"https://huggingface.co/datasets/ncbi/TrialGPT-Criterion-Annotations/resolve/main/{quoted}",
            timeout=90,
        )
        pq_dest.write_bytes(raw_pq)

    actual_pq_sha = sha256_file(pq_dest)
    if exp_sha and actual_pq_sha != exp_sha:
        raise RuntimeError(f"SHA mismatch on {pq_dest}: {actual_pq_sha} != {exp_sha}")

    tbl = pq.read_table(pq_dest)
    rows = tbl.to_pylist()
    print(f"  Loaded {len(rows)} physician-annotated criterion rows | columns={tbl.column_names}")
    if rows:
        sample_keys = {k: str(rows[0][k])[:80] for k in rows[0]}
        print(f"  Sample schema preview: {sample_keys}")

    # Identify oncology rows and unique NCT IDs
    oncology_rows = []
    ncbi_oncology_ncts = set()
    for r in rows:
        blob = " ".join(str(v) for v in r.values() if v is not None)
        if ONCOLOGY_KEYWORDS.search(blob):
            oncology_rows.append(r)
            for m in re.findall(r"NCT\d{8}", blob):
                ncbi_oncology_ncts.add(m)

    print(
        f"  Identified {len(oncology_rows)} oncology physician-annotated criterion evaluations across {len(ncbi_oncology_ncts)} unique NCT trials."
    )

    # Combine PERSEPHONE verified oncology trials + NCBI oncology NCT IDs
    vt = json.loads(VERIFIED_TRIALS_PATH.read_text(encoding="utf-8")).get("verified", {})
    persephone_ncts = sorted(vt.keys())
    all_target_ncts = sorted(set(persephone_ncts) | ncbi_oncology_ncts)
    print(f"[2/3] Freezing {len(all_target_ncts)} live ClinicalTrials.gov v2 protocol records...")

    frozen_studies: Dict[str, Any] = {}
    for idx, nct_id in enumerate(all_target_ncts, 1):
        rec = fetch_ctgov_study(nct_id)
        if rec is not None and rec["eligibility"]["eligibility_criteria_raw"]:
            rec["in_persephone_verified_registry"] = nct_id in vt
            rec["in_ncbi_physician_gold"] = nct_id in ncbi_oncology_ncts
            frozen_studies[nct_id] = rec
        if idx % 10 == 0 or idx == len(all_target_ncts):
            print(f"  Frozen {len(frozen_studies)}/{idx} ClinicalTrials.gov protocols")

    frozen_doc = {
        "schema_version": "1.0",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_api": "ClinicalTrials.gov REST API v2 (https://clinicaltrials.gov/api/v2/studies/{NCT_ID})",
        "preregistration_path": "research/preregistration/bm13_trial_matching.md",
        "preregistration_sha256": prereg_sha,
        "total_frozen_protocols": len(frozen_studies),
        "persephone_registry_protocols_frozen": sum(1 for v in frozen_studies.values() if v["in_persephone_verified_registry"]),
        "ncbi_physician_benchmark_protocols_frozen": sum(1 for v in frozen_studies.values() if v["in_ncbi_physician_gold"]),
        "protocols": frozen_studies,
    }
    FROZEN_PROTOCOLS_OUT.parent.mkdir(parents=True, exist_ok=True)
    FROZEN_PROTOCOLS_OUT.write_text(json.dumps(frozen_doc, indent=2) + "\n", encoding="utf-8")
    frozen_sha = sha256_file(FROZEN_PROTOCOLS_OUT)

    manifest_doc = {
        "schema_version": "1.0",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "preregistration_sha256": prereg_sha,
        "ncbi_physician_criterion_annotations": {
            "source_repository": "ncbi/TrialGPT-Criterion-Annotations",
            "source_commit": "1cfcafde94a1560a33b4addc1638664fe28fc059",
            "citation": "Jin Q et al., Matching patients to clinical trials with large language models, Nature Communications 15:9074, 2024 (NIH/NLM NCBI)",
            "license": "NCBI / U.S. Government Public Domain work (CC0 / Public Domain)",
            "local_parquet_file": f"data/trial_benchmarks/{pq_dest.name}",
            "parquet_sha256": actual_pq_sha,
            "total_criterion_rows": len(rows),
            "oncology_criterion_rows": len(oncology_rows),
            "unique_oncology_nct_trials": len(ncbi_oncology_ncts),
            "columns": tbl.column_names,
            "ground_truth_independence": "100% external human physician consensus at NIH/NCBI; zero PERSEPHONE parser involvement.",
        },
        "frozen_clinicaltrials_gov_corpus": {
            "path": "research/evidence_extensions/bm13_trials/frozen_protocols.json",
            "sha256": frozen_sha,
            "total_protocols": len(frozen_studies),
        },
    }
    PROVENANCE_MANIFEST_OUT.write_text(json.dumps(manifest_doc, indent=2) + "\n", encoding="utf-8")

    guidelines_md = f"""# BM-13 Independent Protocol & Physician Annotation Provenance

- **Preregistration:** `research/preregistration/bm13_trial_matching.md` (`SHA-256: {prereg_sha}`)
- **Frozen Protocol Snapshot:** `research/evidence_extensions/bm13_trials/frozen_protocols.json` (`{len(frozen_studies)}` live `ClinicalTrials.gov` v2 protocols, `SHA-256: {frozen_sha}`)
- **Physician Criterion Gold Standard:** `ncbi/TrialGPT-Criterion-Annotations` (`SHA-256: {actual_pq_sha}`, `{len(oncology_rows)}` oncology criterion evaluations across `{len(ncbi_oncology_ncts)}` oncology `NCT` protocols)

## 1. Independence of Ground Truth (Zero Circularity Guarantee)

1. **External Physician Consensus (`Cohort 1`):**
   - Sourced directly from the National Library of Medicine / NCBI (`Jin et al., Nature Communications 2024`).
   - Three physician annotators independently labeled de-identified patient clinical summaries from TREC Clinical Trials against verbatim `ClinicalTrials.gov` inclusion and exclusion criteria into explicit epistemic categories (`included` / `not included`, `excluded` / `not excluded`, `not enough information`, and `not applicable`).
   - **PERSEPHONE's `EligibilityExtractor` had zero role in selecting, parsing, or labeling these annotations.**
2. **Frozen Live `ClinicalTrials.gov` Protocol Corpus (`{len(frozen_studies)}` `NCT` Trials):**
   - Retrieved directly from `https://clinicaltrials.gov/api/v2/studies/{{NCT_ID}}` with individual raw JSON response SHA-256 digests, preserving verbatim `eligibilityCriteria` prose, age/sex bounds, recruitment status, phases, conditions, and interventions.
3. **Genuine TCGA Multi-Cancer Missingness & Allele Safety Audit (`Cohort 2`):**
   - Uses real de-identified TCGA PanCanAtlas patient records (`cdr.tsv` + `mc3.tsv.gz`) where somatic alleles, cancer histology, age, and AJCC stage are observed, while ECOG performance status and acute laboratory panels (`eGFR`, `ANC`, `platelets`, `bilirubin`) are genuinely unrecorded.
   - Per protocol safety rules, any patient lacking mandatory protocol laboratory/ECOG measurements **must** be classified `INDETERMINATE` (when no observed exclusion is violated) or `INELIGIBLE` (when an observed molecular/histology/stage/age exclusion is violated), never silently `ELIGIBLE`. Because TCGA lacks chart-level physician trial adjudication, Cohort 2 claims are explicitly bounded to molecular/clinical exclusion accuracy and missing-data abstention safety.
"""
    GUIDELINES_OUT.write_text(guidelines_md, encoding="utf-8")
    print(f"[3/3] Wrote {FROZEN_PROTOCOLS_OUT.relative_to(ROOT)} ({len(frozen_studies)} protocols) and provenance docs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
