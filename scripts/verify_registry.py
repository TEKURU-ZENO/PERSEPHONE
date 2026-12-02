#!/usr/bin/env python3
"""
scripts/verify_registry.py

Checks the citation and trial registries against PubMed and ClinicalTrials.gov. Exits non-zero if a
record differs, so a PMID that points to a different paper cannot stay on the verified list.

This confirms that identifiers match their records. It does not show that a paper supports a claim.
"""

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
PMIDS_PATH = ROOT_DIR / "datasets" / "knowledge" / "verified_pmids.json"
TRIALS_PATH = ROOT_DIR / "datasets" / "knowledge" / "verified_trials.json"
PUBMED_SUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&retmode=json&id="
TRIAL_RECORD = "https://clinicaltrials.gov/api/v2/studies/{}?fields=protocolSection.statusModule.overallStatus"
TRIAL_STATUS_WORDS = {"NOT_YET_RECRUITING": "Not yet recruiting", "ACTIVE_NOT_RECRUITING": "Active, not recruiting"}
REQUEST_PAUSE_SECONDS = 0.2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.http_retry import read_text  # noqa: E402


def _get_json(url: str) -> Dict:
    return json.loads(read_text(url, {"User-Agent": "PERSEPHONE-registry-audit"}, 30))


def _normalized(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def status_words(api_status: str) -> str:
    return TRIAL_STATUS_WORDS.get(api_status, api_status.replace("_", " ").capitalize())


def audit_pmids(entries: Dict[str, Dict], records: Dict[str, Dict]) -> List[str]:
    problems = []
    for pmid, entry in entries.items():
        record = records.get(pmid)
        if not record or "title" not in record:
            problems.append(f"PMID {pmid} ({entry.get('matched_trial')}): not found on PubMed.")
            continue
        if _normalized(record["title"]) != _normalized(entry.get("title", "")):
            problems.append(f"PMID {pmid} ({entry.get('matched_trial')}): PubMed title is '{record['title']}', registry says '{entry.get('title')}'.")
        doi = next((a["value"] for a in record.get("articleids", []) if a.get("idtype") == "doi"), None)
        if doi and doi.lower() != str(entry.get("doi", "")).lower():
            problems.append(f"PMID {pmid} ({entry.get('matched_trial')}): PubMed DOI is {doi}, registry says {entry.get('doi')}.")
    return problems


def audit_trials(verified: Dict[str, Dict], statuses: Dict[str, str]) -> List[str]:
    problems = []
    for nct_id, trial in verified.items():
        live = statuses.get(nct_id)
        if live is None:
            problems.append(f"{nct_id}: not found on ClinicalTrials.gov.")
        elif status_words(live) != trial.get("status"):
            problems.append(f"{nct_id}: live status is '{status_words(live)}', registry says '{trial.get('status')}'.")
    return problems


def audit_links(entries: Dict[str, Dict], verified: Dict[str, Dict]) -> List[str]:
    return [f"PMID {pmid}: {e['nct_id']} is not in verified_trials.json." for pmid, e in entries.items()
            if e.get("nct_id") and e["nct_id"] not in verified]


def main() -> int:
    argparse.ArgumentParser(description="Check citation and trial registries against their live sources.").parse_args()
    entries = json.loads(PMIDS_PATH.read_text(encoding="utf-8"))["verified"]
    verified = json.loads(TRIALS_PATH.read_text(encoding="utf-8"))["verified"]
    records = _get_json(PUBMED_SUMMARY + ",".join(entries))["result"]
    statuses = {}
    for nct_id in verified:
        try:
            statuses[nct_id] = _get_json(TRIAL_RECORD.format(nct_id))["protocolSection"]["statusModule"]["overallStatus"]
        except urllib.error.HTTPError as err:
            if err.code != 404:
                raise
        time.sleep(REQUEST_PAUSE_SECONDS)
    problems = audit_pmids(entries, records) + audit_trials(verified, statuses) + audit_links(entries, verified)
    for problem in problems:
        print(problem)
    print(f"Checked {len(entries)} PMIDs and {len(verified)} trials: {len(problems)} problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
