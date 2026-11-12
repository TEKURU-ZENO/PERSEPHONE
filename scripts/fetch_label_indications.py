#!/usr/bin/env python3
"""
scripts/fetch_label_indications.py

Fetches the Indications and Usage section of current US drug labels from DailyMed (National Library of Medicine,
public domain) for a list of targeted cancer drugs, and saves them as a snapshot for building a benchmark.

    python scripts/fetch_label_indications.py
"""

import datetime
import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
OUTPUT = ROOT_DIR / "tests" / "independent_benchmark_v4" / "label_indications_snapshot.json"
DAILYMED = "https://dailymed.nlm.nih.gov/dailymed/services/v2"
USER_AGENT = "PERSEPHONE-benchmark-builder"
INDICATIONS_CODE = "34067-9"
NS = {"v3": "urn:hl7-org:v3"}

DRUGS = sorted(set("""
abemaciclib adagrasib afatinib alectinib alpelisib amivantamab asciminib avapritinib binimetinib bosutinib brigatinib
cabozantinib capivasertib capmatinib ceritinib cetuximab cobimetinib crizotinib dabrafenib dacomitinib dasatinib
dostarlimab elacestrant enasidenib encorafenib ensartinib entrectinib erdafitinib erlotinib everolimus futibatinib
gefitinib gilteritinib imatinib inavolisib ivosidenib lapatinib larotrectinib lorlatinib midostaurin mobocertinib neratinib
nilotinib niraparib olaparib olutasidenib osimertinib palbociclib panitumumab pembrolizumab pemigatinib pertuzumab
ponatinib pralsetinib quizartinib regorafenib repotrectinib revumenib ribociclib ripretinib rucaparib selpercatinib
selumetinib sotorasib sunitinib talazoparib tazemetostat tepotinib tovorafenib trametinib trastuzumab tucatinib
vandetanib vemurafenib vorasidenib zanubrutinib zongertinib
""".split()))


def get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def text_of(element) -> str:
    return re.sub(r"\s+", " ", " ".join(element.itertext())).strip()


def indications(drug: str):
    """The most recently published label whose generic name is this drug, and its Indications and Usage text."""
    listing = json.loads(get(f"{DAILYMED}/spls.json?" + urllib.parse.urlencode({"drug_name": drug, "pagesize": 50})))
    candidates = [s for s in listing.get("data", []) if drug.lower() in s.get("title", "").lower()]
    for spl in sorted(candidates, key=lambda s: s.get("published_date", ""), reverse=True):
        root = ET.fromstring(get(f"{DAILYMED}/spls/{spl['setid']}.xml"))
        for section in root.iter("{urn:hl7-org:v3}section"):
            code = section.find("v3:code", NS)
            if code is not None and code.get("code") == INDICATIONS_CODE:
                text = text_of(section)
                if text:
                    return {"setid": spl["setid"], "title": spl.get("title"), "published": spl.get("published_date"), "indications": text}
        time.sleep(0.3)
    return None


def main() -> int:
    labels, missing = {}, []
    for drug in DRUGS:
        try:
            found = indications(drug)
        except Exception as err:
            found = None
            print(f"{drug}: {type(err).__name__} {err}")
        if found:
            labels[drug] = found
        else:
            missing.append(drug)
        time.sleep(0.3)
    text = json.dumps(labels, sort_keys=True, ensure_ascii=False)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({
        "source": "DailyMed, U.S. National Library of Medicine; label text is U.S. Government work",
        "retrieved_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "section": "Indications and Usage (LOINC 34067-9)", "missing": missing,
        "labels_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "labels": labels,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(labels)} labels; missing: {missing}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
