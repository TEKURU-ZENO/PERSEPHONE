"""
SMILES for every GDSC2 drug, for CellGemma's prompt: Tahoe-100M's metadata where the drug is there, otherwise
PubChem by name (PUG REST). Answers are cached in data/gdsc/pubchem_smiles.json; unresolved names are recorded as
null and the drug is left out of the test.
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.python.compute.cell_response import gdsc_join as J  # noqa: E402

URL = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{}/property/SMILES,CanonicalSMILES,IsomericSMILES/JSON"


def pubchem(name):
    try:
        with urllib.request.urlopen(URL.format(urllib.parse.quote(name)), timeout=30) as r:
            props = json.load(r)["PropertyTable"]["Properties"][0]
        return props.get("SMILES") or props.get("IsomericSMILES") or props.get("CanonicalSMILES"), props.get("CID")
    except (urllib.error.HTTPError, urllib.error.URLError, KeyError, IndexError, TimeoutError):
        return None, None


def main():
    cache = json.loads(J.SMILES_CACHE.read_text(encoding="utf-8")) if J.SMILES_CACHE.exists() else {}
    tahoe = {row.key: (row.canonical_smiles, row.pubchem_cid) for row in J.tahoe_drugs().itertuples()}
    names = sorted(J.load_responses().DRUG_NAME.unique())
    for name in names:
        if name in cache:
            continue
        key = J.normalise_name(name)
        if key in tahoe and tahoe[key][0]:
            cache[name] = {"smiles": tahoe[key][0], "source": "Tahoe-100M drug_metadata", "pubchem_cid": tahoe[key][1]}
        else:
            smiles, cid = pubchem(name)
            cache[name] = {"smiles": smiles, "source": "PubChem by name" if smiles else "unresolved", "pubchem_cid": cid}
            time.sleep(0.25)
        J.SMILES_CACHE.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")
    resolved = sum(1 for v in cache.values() if v["smiles"])
    print(f"{resolved} of {len(names)} drugs have SMILES; unresolved: {sorted(k for k, v in cache.items() if not v['smiles'])}")


if __name__ == "__main__":
    main()
