"""
Downloads the open datasets the forecasting tests use and checks each file against its recorded SHA-256.
data/ is not tracked by git; this script is how a fresh checkout gets the files.

    python scripts/fetch_open_datasets.py
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASETS = [
    {
        "name": "Ghaffari Laleh et al. 2022, PLOS Comput Biol e1009822, S1 Data (CC BY 4.0)",
        "url": "https://journals.plos.org/ploscompbiol/article/file?type=supplementary&id=10.1371/journal.pcbi.1009822.s006",
        "path": ROOT / "data" / "tumor_growth_laleh" / "pcbi.1009822.s006.xlsx",
        "sha256": "ffca72e8b9a54129d2245c315ba89d8169e63dbd2c971119a63f454e5fe63e3d",
    },
    {
        "name": "Gao et al. 2015, Nature Medicine 21:1318, Supplementary Table 2 (PDX encyclopedia; publisher's terms apply)",
        "url": "https://static-content.springer.com/esm/art%3A10.1038%2Fnm.3954/MediaObjects/41591_2015_BFnm3954_MOESM10_ESM.xlsx",
        "path": ROOT / "data" / "pdxe" / "nm.3954-S2.xlsx",
        "sha256": "c4b9a6903a4d1f76e3ddca4199039776d56bb99970aa5b7abe4f3abd732a0c6d",
    },
    # CellGemma drug-sensitivity test (research/preregistration/cellgemma.md)
    {
        "name": "GDSC2 fitted dose response, release 8.4 (Sanger, cancerrxgene.org)",
        "url": "https://ftp.sanger.ac.uk/pub/project/cancerrxgene/releases/current_release/GDSC2_fitted_dose_response_24Jul22.csv",
        "path": ROOT / "data" / "gdsc" / "GDSC2_fitted_dose_response_24Jul22.csv",
        "sha256": "9d6dc82b9a072bb00b6139dcd6c4c11de1e047f210382fb726e92ab8dd0eae2a",
    },
    {
        "name": "GDSC screened compounds, release 8.4",
        "url": "https://ftp.sanger.ac.uk/pub/project/cancerrxgene/releases/current_release/screened_compounds_rel_8.4.csv",
        "path": ROOT / "data" / "gdsc" / "screened_compounds_rel_8.4.csv",
        "sha256": "d3cbb8b595980b36bf92d54af1da1dd995d2e2ce624c7cc70aacf2a754dce782",
    },
    {
        "name": "GDSC binary genetic features (GDSCtools MoBEMs); unzip into data/gdsc/mobems",
        "url": "https://ftp.sanger.ac.uk/pub/project/cancerrxgene/releases/current_release/GDSCtools_mobems.zip",
        "path": ROOT / "data" / "gdsc" / "GDSCtools_mobems.zip",
        "sha256": "b7ffea9edf6193506bf085e847035a7b4babfe3499eb7704a27246d99aee60bf",
    },
    {
        "name": "DepMap 24Q4 Model.csv (figshare 27993248)",
        "url": "https://ndownloader.figshare.com/files/51065297",
        "path": ROOT / "data" / "depmap_24q4" / "Model.csv",
        "md5": "675210d17675f3517b0ce39a3c274f16",
    },
    {
        "name": "DepMap 24Q4 OmicsDefaultModelProfiles.csv",
        "url": "https://ndownloader.figshare.com/files/51065339",
        "path": ROOT / "data" / "depmap_24q4" / "OmicsDefaultModelProfiles.csv",
        "md5": "4d342a03701c0a4c0742fedb56c1de40",
    },
    {
        "name": "DepMap 24Q4 OmicsExpressionGenesExpectedCountProfile.csv (446 MB)",
        "url": "https://ndownloader.figshare.com/files/51065477",
        "path": ROOT / "data" / "depmap_24q4" / "OmicsExpressionGenesExpectedCountProfile.csv",
        "md5": "0cf3ab585fa9571186a1f5e92bc15ccb",
    },
    {
        "name": "Tahoe-100M drug metadata (tahoebio/Tahoe-100M)",
        "url": "https://huggingface.co/datasets/tahoebio/Tahoe-100M/resolve/main/metadata/drug_metadata.parquet",
        "path": ROOT / "data" / "tahoe" / "drug_metadata.parquet",
        "sha256": "7a04c7a6611e74c92253163b994ff0a47191928ee7511f1c2ca508cee0e79f28",
    },
    {
        "name": "MSigDB hallmark gene sets 2023.2 (CC BY 4.0)",
        "url": "https://data.broadinstitute.org/gsea-msigdb/msigdb/release/2023.2.Hs/h.all.v2023.2.Hs.symbols.gmt",
        "path": ROOT / "data" / "reference" / "h.all.v2023.2.Hs.symbols.gmt",
        "sha256": "8ff1f036f0988c99d42cf9e5ea24d355f10b8ece5e0d4f6edf26a0458f480780",
    },
]


def digest(path: Path, algorithm: str = "sha256") -> str:
    h = hashlib.new(algorithm)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    failed = 0
    for d in DATASETS:
        path = d["path"]
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            print(f"Downloading {d['name']}")
            request = urllib.request.Request(d["url"], headers={"User-Agent": "Mozilla/5.0 (research data fetch)"})
            with urllib.request.urlopen(request, timeout=300) as r, open(path, "wb") as out:
                out.write(r.read())
        algorithm = "sha256" if "sha256" in d else "md5"
        got = digest(path, algorithm)
        ok = got == d[algorithm]
        failed += not ok
        print(f"{'OK  ' if ok else 'BAD '} {path.relative_to(ROOT)}  {algorithm} {got}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
