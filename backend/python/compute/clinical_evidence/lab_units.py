"""
backend/python/compute/clinical_evidence/lab_units.py

Checks that safety labs are in the units the rules expect. A value outside a plausible range is refused, with
the likely cause, and never converted, because guessing a unit wrongly would move a patient across a safety limit.
The dashboard's patient form uses the same limits, in PatientEntry.js.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class LabSpec:
    unit: str
    low: float
    high: float
    below_hint: Optional[str] = None
    above_hint: Optional[str] = None


LAB_SPECS: Dict[str, LabSpec] = {
    "eGFR": LabSpec("mL/min/1.73m²", 1.0, 200.0, above_hint="eGFR above 200 is not plausible."),
    "AST_ALT_xULN": LabSpec("× upper limit of normal", 0.05, 100.0, above_hint="This looks like U/L. Divide by the lab's upper limit of normal."),
    "bilirubin_xULN": LabSpec("× upper limit of normal", 0.05, 50.0, above_hint="This looks like µmol/L. Divide by the lab's upper limit of normal."),
    "ANC": LabSpec("cells/µL", 50.0, 100000.0, below_hint="This looks like ×10⁹/L. Multiply by 1000 for cells/µL."),
    "platelets": LabSpec("/µL", 2000.0, 2000000.0, below_hint="This looks like ×10⁹/L. Multiply by 1000 for /µL."),
    "QTc": LabSpec("ms", 250.0, 700.0, below_hint="This looks like seconds. Multiply by 1000 for ms."),
}


def check_labs(labs: Optional[Dict[str, Any]]) -> Tuple[Dict[str, float], List[str]]:
    """Returns the labs as numbers, and a problem for each value that is not a plausible number in its unit."""
    values: Dict[str, float] = {}
    problems: List[str] = []
    for name, raw in (labs or {}).items():
        if raw is None or raw == "":
            continue
        spec = LAB_SPECS.get(name)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            problems.append(f"{name} must be a number, not {raw!r}.")
            continue
        if spec is None:
            values[name] = value
            continue
        if value < spec.low:
            problems.append(f"{name} = {raw} is below the plausible range for {spec.unit} ({spec.low:g} to {spec.high:g}). {spec.below_hint or ''}".strip())
        elif value > spec.high:
            problems.append(f"{name} = {raw} is above the plausible range for {spec.unit} ({spec.low:g} to {spec.high:g}). {spec.above_hint or ''}".strip())
        else:
            values[name] = value
    return values, problems


def require_valid_labs(labs: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """The labs as numbers, or a ValueError naming every problem."""
    values, problems = check_labs(labs)
    if problems:
        raise ValueError("Lab values were refused: " + " ".join(problems))
    return values
