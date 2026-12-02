"""
Loader for the public tumour-size benchmark of Ghaffari Laleh et al. (PLOS Comput Biol 2022, e1009822, S1 Data):
the longest diameter of one target lesion per patient, over time, from five atezolizumab trials in non-small-cell
lung cancer and bladder cancer. The file names studies and arms only as Study_N_Arm_M.

The spreadsheet is read with the standard library, so no spreadsheet package is needed.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[5]
DATA_FILE = ROOT / "data" / "tumor_growth_laleh" / "pcbi.1009822.s006.xlsx"
DATA_SHA256 = "ffca72e8b9a54129d2245c315ba89d8169e63dbd2c971119a63f454e5fe63e3d"
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
COLUMNS = ("Patient_Anonmyized", "Treatment_Day", "TargetLesionLongDiam_mm", "Study_Arm")


@dataclass
class TumorSeries:
    patient_id: str            # the file's anonymised number, kept as written
    study: str                 # "Study_4"
    arm: str                   # "Study_4_Arm_1"
    days: List[float] = field(default_factory=list)
    diameters_mm: List[float] = field(default_factory=list)
    not_evaluable: int = 0     # visits recorded without a measurement; dropped, and counted here

    @property
    def key(self) -> str:
        return f"{self.study}:{self.patient_id}"


def _rows(path: Path):
    """Each sheet's rows as lists of cell text, header first."""
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(f"{_NS}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{_NS}t")))
        for name in sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)):
            sheet = []
            for row in ET.fromstring(z.read(name)).find(f"{_NS}sheetData").findall(f"{_NS}row"):
                cells: Dict[str, str] = {}
                for c in row.findall(f"{_NS}c"):
                    column = re.match(r"[A-Z]+", c.get("r")).group(0)
                    if c.get("t") == "inlineStr":
                        cells[column] = "".join(t.text or "" for t in c.iter(f"{_NS}t"))
                        continue
                    v = c.find(f"{_NS}v")
                    if v is None or v.text is None:
                        continue
                    cells[column] = shared[int(v.text)] if c.get("t") == "s" else v.text
                sheet.append([cells.get(col) for col in "ABCD"])
            yield name, sheet


def load_tumor_series(path: Path = DATA_FILE, verify_hash: bool = True) -> Tuple[List[TumorSeries], Dict[str, int]]:
    """
    Every patient's series, sorted by day, and a count of what was dropped. Nothing is filled in: a visit with no
    measurement is dropped and counted, and two measurements on the same day are averaged and counted.
    """
    if verify_hash:
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if digest != DATA_SHA256:
            raise ValueError(f"{path} does not match the recorded SHA-256; it is not the file the designs were written for.")
    report = {"rows": 0, "not_evaluable_rows": 0, "unreadable_rows": 0, "same_day_duplicates": 0}
    raw: Dict[str, TumorSeries] = {}
    points: Dict[str, Dict[float, List[float]]] = {}
    for _, sheet in _rows(path):
        if not sheet or tuple(sheet[0]) != COLUMNS:
            raise ValueError(f"Unexpected header {sheet[0] if sheet else None}")
        for pid, day, diameter, arm in sheet[1:]:
            report["rows"] += 1
            if pid is None or day is None or arm is None:
                report["unreadable_rows"] += 1
                continue
            study = "_".join(arm.split("_")[:2])
            series = raw.setdefault(f"{study}:{pid}", TumorSeries(patient_id=pid, study=study, arm=arm))
            try:
                value, when = float(diameter), float(day)
            except (TypeError, ValueError):
                series.not_evaluable += 1
                report["not_evaluable_rows"] += 1
                continue
            if value < 0:
                report["unreadable_rows"] += 1
                continue
            points.setdefault(series.key, {}).setdefault(when, []).append(value)
    out = []
    for key, series in raw.items():
        for when in sorted(points.get(key, {})):
            values = points[key][when]
            report["same_day_duplicates"] += len(values) - 1
            series.days.append(when)
            series.diameters_mm.append(sum(values) / len(values))
        out.append(series)
    report["patients"] = len(out)
    return sorted(out, key=lambda s: s.key), report
