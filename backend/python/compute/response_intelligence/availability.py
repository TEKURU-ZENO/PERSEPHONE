"""
What the response module may and may not report.

PERSEPHONE has no model of treatment response, survival, tumour kinetics or resistance risk that has been trained
or validated on patient outcomes. The earlier code produced these numbers from hand-set rules and filled missing
inputs with fixed values (BRCA1, olaparib, an HRD score of 58 and so on), with "confidence" values that were not
measured. Those outputs were removed. Each now comes back as not available, with the reason and the inputs that
were missing, so nothing on screen or on the agent blackboard looks like a prediction when it is not one.
"""

from typing import Dict, Iterable, List, Optional

NOT_AVAILABLE = "NOT_AVAILABLE"
NO_OUTCOME_MODEL = (
    "No model in PERSEPHONE has been trained or validated on patient outcomes for this, so no value is estimated. "
    "The earlier rule-based numbers were removed because they were not measurements."
)


def not_available(name: str, reason: str = NO_OUTCOME_MODEL, missing: Iterable[str] = (), **extra) -> Dict:
    """A result that says plainly it is not available. value is None, so no caller can mistake it for a number."""
    return {
        "name": name,
        "status": NOT_AVAILABLE,
        "value": None,
        "confidence": None,
        "uncertainty": None,
        "reason": reason,
        "missing_inputs": sorted(set(missing)),
        "evidence_basis": [],
        "calibration_status": "not available",
        **extra,
    }


def missing_features(vector, wanted: Dict[str, List[str]]) -> List[str]:
    """Names of the wanted features, by category, that the record did not provide."""
    return [name for category, names in wanted.items() for name in names if vector.get_feature(category, name) is None]


def number(value) -> Optional[float]:
    """A provided value as a float, or None when it is missing, blank or not a number."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result else None  # NaN counts as missing
