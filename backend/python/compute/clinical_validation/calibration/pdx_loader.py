"""
Loader for the tumour-volume curves of the Novartis PDX encyclopedia (Gao et al., Nature Medicine 2015, 21:1318,
Supplementary Table 2, sheet "PCT raw data"): one mouse per tumour model per treatment, volume in mm3 over days.

The workbook is 122 MB and read with the standard library; the parsed sheet is cached beside it as CSV.
"""
from __future__ import annotations

import csv
import hashlib
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[5]
DATA_FILE = ROOT / "data" / "pdxe" / "nm.3954-S2.xlsx"
DATA_SHA256 = "c4b9a6903a4d1f76e3ddca4199039776d56bb99970aa5b7abe4f3abd732a0c6d"
SHEET = "PCT raw data"
COLUMNS = ("Model", "Tumor Type", "Treatment", "Volume (mm3)", "body weight (g)", "Days Post T0", "% TVol Difference", "% BW Difference")
SEP = "@"
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


@dataclass
class PdxSeries:
    model: str
    tumor_type: str
    treatment: str
    days: List[float] = field(default_factory=list)
    volumes_mm3: List[float] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.model}{SEP}{self.treatment}"


def _sheet_rows(path: Path, sheet_name: str):
    with zipfile.ZipFile(path) as z:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rid = next(s.get(f"{_REL}id") for s in wb.iter(f"{_NS}sheet") if s.get("name") == sheet_name)
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in rels if r.get("Id") == rid)
        member = "xl/" + target.lstrip("/").removeprefix("xl/")
        shared = ["".join(t.text or "" for t in si.iter(f"{_NS}t"))
                  for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(f"{_NS}si")]
        for _, el in ET.iterparse(z.open(member)):
            if el.tag != f"{_NS}row":
                continue
            cells: Dict[int, str] = {}
            for c in el.findall(f"{_NS}c"):
                col = re.match(r"[A-Z]+", c.get("r")).group(0)
                index = sum((ord(ch) - 64) * 26 ** i for i, ch in enumerate(reversed(col))) - 1
                v = c.find(f"{_NS}v")
                if v is not None and v.text is not None:
                    cells[index] = shared[int(v.text)] if c.get("t") == "s" else v.text
            yield [cells.get(i) for i in range(len(COLUMNS))]
            el.clear()


def _cached_rows(path: Path):
    cache = path.with_name(path.stem + ".pct_raw.csv")
    if cache.exists() and cache.stat().st_mtime >= path.stat().st_mtime:
        with open(cache, newline="", encoding="utf-8") as f:
            yield from ([None if v == "" else v for v in row] for row in csv.reader(f))
        return
    rows = list(_sheet_rows(path, SHEET))
    with open(cache, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["" if v is None else v for v in row] for row in rows])
    yield from rows


def load_pdx_series(path: Path = DATA_FILE, verify_hash: bool = True) -> Tuple[List[PdxSeries], Dict[str, int]]:
    """Every model-treatment curve, sorted by day. Rows that cannot be read are dropped and counted; same-day
    measurements are averaged and counted; nothing is filled in."""
    if verify_hash:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != DATA_SHA256:
            raise ValueError(f"{path} does not match the recorded SHA-256.")
    rows = iter(_cached_rows(Path(path)))
    header = tuple(next(rows))
    if header != COLUMNS:
        raise ValueError(f"Unexpected header {header}")
    report = {"rows": 0, "unreadable_rows": 0, "missing_tumor_type_rows": 0, "same_day_duplicates": 0}
    series: Dict[str, PdxSeries] = {}
    points: Dict[str, Dict[float, List[float]]] = {}
    for model, tumor_type, treatment, volume, _bw, day, *_ in rows:
        report["rows"] += 1
        try:
            v, d = float(volume), float(day)
        except (TypeError, ValueError):
            report["unreadable_rows"] += 1
            continue
        if model is None or treatment is None or v < 0:
            report["unreadable_rows"] += 1
            continue
        if tumor_type is None:
            report["missing_tumor_type_rows"] += 1
            continue
        s = series.setdefault(f"{model}{SEP}{treatment}", PdxSeries(model=model, tumor_type=tumor_type, treatment=treatment))
        points.setdefault(s.key, {}).setdefault(d, []).append(v)
    for key, s in series.items():
        for d in sorted(points[key]):
            values = points[key][d]
            report["same_day_duplicates"] += len(values) - 1
            s.days.append(d)
            s.volumes_mm3.append(sum(values) / len(values))
    report["series"] = len(series)
    report["models"] = len({s.model for s in series.values()})
    return sorted(series.values(), key=lambda s: s.key), report
