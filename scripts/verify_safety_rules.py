#!/usr/bin/env python3
"""
scripts/verify_safety_rules.py

Checks datasets/knowledge/safety_rules.json against its live sources: each label phrase against the
current DailyMed label, each RxCUI against RxNorm, and the DPYD thresholds against CPIC. Exits non-zero
on any difference, so a changed label fails this check. With --civic it also counts how many CIViC
evidence items support each target rule.
"""

import argparse
import csv
import html
import io
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT_DIR / "datasets" / "knowledge" / "safety_rules.json"
LABEL_URL = "https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{setid}.xml"
RXNORM_URL = "https://rxnav.nlm.nih.gov/REST/rxcui/{rxcui}/properties.json"
CPIC_URL = "https://api.cpicpgx.org/v1/recommendation?select=lookupkey,drugrecommendation&drugid=eq.RxNorm:{rxcui}"
CIVIC_URL = "https://civicdb.org/downloads/nightly/nightly-ClinicalEvidenceSummaries.tsv"
HEADERS = {"User-Agent": "PERSEPHONE-rule-audit"}


def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read().decode("utf-8", "replace")


def normalised(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"[‐-―]", "-", text).replace(" ", " ")
    return re.sub(r"\s+", " ", text).casefold()


def rule_phrases(rules: Dict) -> Iterable[Tuple[str, str, str]]:
    """Yields (where the phrase is used, drug whose label holds it, phrase)."""
    for name, drug in rules["drugs"].items():
        dose = drug.get("dose")
        if dose:
            yield f"dose {name}", name, dose["phrase"]
            if dose.get("inducer_phrase"):
                yield f"inducer dose {name}", name, dose["inducer_phrase"]
    for rule in rules["target_rules"]:
        for source in rule["sources"]:
            yield f"target rule {rule['id']}", source["drug"], source["phrase"]
    for rule in rules["interactions"]:
        yield f"interaction {rule['drug']} with {rule['with']}", rule["drug"], rule["phrase"]
    for rule in rules["organ_rules"]:
        yield f"organ rule {rule['drug']} {rule['lab']}", rule["drug"], rule["phrase"]
    for name, rule in rules["cross_reactivity"].items():
        if rule.get("phrase"):
            yield f"cross-reactivity {name}", rule["drug"], rule["phrase"]
    ugt1a1 = rules["pharmacogenomics"]["ugt1a1"]
    yield "UGT1A1", ugt1a1["drug"], ugt1a1["phrase"]


def audit_phrases(rules: Dict, label_text: Callable[[str], str]) -> List[str]:
    problems = []
    for where, drug, phrase in rule_phrases(rules):
        setid = rules["drugs"][drug]["label_setid"]
        if normalised(phrase) not in label_text(setid):
            problems.append(f"{where}: phrase not in the {drug} label ({setid}): {phrase!r}")
    return problems


def audit_rxcui(rules: Dict, concept_name: Callable[[str], str]) -> List[str]:
    problems = []
    for name, drug in rules["drugs"].items():
        concept = concept_name(drug["rxcui"]).casefold()
        if name.split()[0] not in concept:
            problems.append(f"RxCUI {drug['rxcui']} for {name} is named {concept!r} in RxNorm")
    return problems


def audit_dpyd(rules: Dict, cpic_rows: List[Dict]) -> List[str]:
    problems = []
    for score, expected in rules["pharmacogenomics"]["dpyd"]["recommendations"].items():
        rows = [r for r in cpic_rows if (r.get("lookupkey") or {}).get("DPYD") == score]
        if not rows:
            problems.append(f"CPIC has no capecitabine recommendation for DPYD activity score {score}")
        elif not any(expected.casefold() in r["drugrecommendation"].casefold() for r in rows):
            problems.append(f"CPIC recommendation for DPYD {score} no longer says {expected!r}")
    return problems


def civic_support(rules: Dict, tsv_text: str) -> Dict[str, int]:
    """Counts accepted CIViC predictive items that name a rule's gene and one of its drugs."""
    rows = list(csv.DictReader(io.StringIO(tsv_text), delimiter="\t"))
    drug_class = {name: set(d["classes"]) for name, d in rules["drugs"].items()}
    support = {}
    for rule in rules["target_rules"]:
        members = set(rule.get("drugs", [])) | {n for n, c in drug_class.items() if c & set(rule.get("classes", []))}
        genes = {r["gene"] for r in rule.get("requires", []) + rule.get("blocked_by", [])} | set(rule.get("requires_wild_type", []))
        count = 0
        for row in rows:
            if row.get("evidence_type") != "Predictive" or row.get("evidence_status") != "accepted":
                continue
            therapies = (row.get("therapies") or "").casefold()
            profile = (row.get("molecular_profile") or "").upper()
            if any(m in therapies for m in members) and any(g in profile for g in genes):
                count += 1
        support[rule["id"]] = count
    return support


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the safety rules against DailyMed, RxNorm and CPIC.")
    parser.add_argument("--civic", action="store_true", help="Also count CIViC evidence for each target rule")
    args = parser.parse_args()
    rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))

    label_cache: Dict[str, str] = {}

    def label_text(setid: str) -> str:
        if setid not in label_cache:
            label_cache[setid] = normalised(fetch(LABEL_URL.format(setid=setid)))
        return label_cache[setid]

    def concept_name(rxcui: str) -> str:
        return json.loads(fetch(RXNORM_URL.format(rxcui=rxcui)))["properties"]["name"]

    cpic_rows = json.loads(fetch(CPIC_URL.format(rxcui=urllib.parse.quote(rules["pharmacogenomics"]["dpyd"]["drug_rxnorm"]))))
    problems = audit_phrases(rules, label_text) + audit_rxcui(rules, concept_name) + audit_dpyd(rules, cpic_rows)
    phrase_count = len(list(rule_phrases(rules)))
    print(f"Checked {phrase_count} label phrases, {len(rules['drugs'])} RxCUIs and {len(rules['pharmacogenomics']['dpyd']['recommendations'])} CPIC DPYD recommendations.")

    if args.civic:
        for rule_id, count in civic_support(rules, fetch(CIVIC_URL)).items():
            print(f"  CIViC accepted predictive items for {rule_id}: {count}")

    for problem in problems:
        print(f"PROBLEM: {problem}")
    print(f"{len(problems)} problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
