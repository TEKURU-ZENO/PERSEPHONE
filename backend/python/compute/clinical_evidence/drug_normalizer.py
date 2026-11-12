"""
backend/python/compute/clinical_evidence/drug_normalizer.py

Finds drugs in free text and maps them to one ingredient with its RxNorm ID, covering generic names,
brand names, regimens such as CAPOX and class terms such as "PARP inhibitor". Also reads doses as a
total daily amount. Names and label limits come from datasets/knowledge/safety_rules.json.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parents[4]
RULES_PATH = ROOT_DIR / "datasets" / "knowledge" / "safety_rules.json"

# Words that show the drug is being ruled out, not recommended.
_NEGATION_BEFORE = re.compile(
    r"(?:\bavoid(?:s|ing)?|\bnot\b|\bno\b|\bwithout\b|\binstead\s+of|\brather\s+than|\bdo\s+not\s+(?:use|give|start)|\bdon't\s+(?:use|give)|\bcontraindicat\w+\s+(?:to|for|with)?|"
    r"\bdiscontinu\w+|\bstop(?:ping)?|\bhold(?:ing)?|\bexclud\w+|\bagainst|\bnever)\s*(?:[\w-]+\s+){0,3}$",
    re.IGNORECASE,
)
_NEGATION_AFTER = re.compile(
    r"^\s*(?:\([^)]*\)\s*)?(?:is|are|should\s+be|must\s+be|was)?\s*(?:not\s+(?:recommended|indicated|appropriate|advised)|contraindicated|avoided|excluded)\b",
    re.IGNORECASE,
)
# A drug named as the cause of a past reaction is history, not a recommendation.
_REACTION_BEFORE = re.compile(r"\b(?:allerg\w+|hypersensitiv\w+|anaphyla\w+|reactions?|intoleran\w+)\s+(?:to|with|from|after|on)\s+(?:[\w-]+\s+){0,1}$", re.IGNORECASE)
_REACTION_AFTER = re.compile(r"^(?:[\s-]+induced)?\s*(?:\([^)]*\)\s*)?(?:allerg\w+|hypersensitiv\w+|anaphyla\w+|intoleran\w+)", re.IGNORECASE)
# Names a drug may have without being in safety_rules.json, by the WHO INN and USAN stems for cancer drugs: kinase and
# other enzyme inhibitors (-nib, which covers -tinib, -anib, -denib and -menib), mTOR inhibitors (-limus), methyltransferase
# inhibitors (-metostat), estrogen receptor degraders (-strant), antibodies (-mab) and antibody-drug conjugates. A name
# found this way still has to be supported by the evidence, so recognising more names never lets more drugs through.
# Before November 2026 only a few of these stems were recognised, so a recommendation of, say, asciminib or vorasidenib
# was rejected as naming no supported treatment, whatever the evidence said.
_UNKNOWN_DRUG_SUFFIX = re.compile(
    r"\b[a-z]{3,}(?:nib|ciclib|parib|rasib|lisib|sertib|degib|zomib|lutamide|limus|metostat|strant|vedotin|deruxtecan|govitecan|mab|mab-[a-z]{4})\b",
    re.IGNORECASE)


def _unknown_drug_suffix() -> "re.Pattern":
    return _UNKNOWN_DRUG_SUFFIX

_AMOUNT = re.compile(
    r"(?:(?P<count>\d+|one|two|three|four|five|six)\s*(?:x|×|\*)\s*)?"
    r"(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>mg|milligrams?|g|grams?|mcg|µg|ug|micrograms?)\b"
    r"(?P<per>\s*/\s*(?:m\s*2|m²|m\^2|kg|day|d)\b|\s+per\s+(?:day|m2|kg)\b)?",
    re.IGNORECASE,
)
_FREQUENCIES: Tuple[Tuple[re.Pattern, int], ...] = (
    (re.compile(r"\b(?:q\.?i\.?d\.?|four\s+times|q\s?6\s?h(?:ours?)?|every\s+6\s+hours?)\b", re.IGNORECASE), 4),
    (re.compile(r"\b(?:t\.?i\.?d\.?|three\s+times|thrice|q\s?8\s?h(?:ours?)?|every\s+8\s+hours?)\b", re.IGNORECASE), 3),
    (re.compile(r"\b(?:b\.?i\.?d\.?|twice|two\s+times|2\s+times|q\s?12\s?h(?:ours?)?|every\s+12\s+hours?)\b", re.IGNORECASE), 2),
    (re.compile(r"\b(?:once|q\.?d\.?|o\.?d\.?|one\s+time|q\s?24\s?h(?:ours?)?|every\s+24\s+hours?|daily|per\s+day|a\s+day|/\s*day)\b", re.IGNORECASE), 1),
)
_INTERVAL_WEEKS = re.compile(r"\b(?:weekly|q\s?\d+\s?w(?:eeks?)?|every\s+\d+\s+weeks?|q\s?\d+\s?d(?:ays?)?|monthly|on\s+days?\b)", re.IGNORECASE)
_WORD_COUNTS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


@lru_cache(maxsize=1)
def load_rules() -> Dict:
    with open(RULES_PATH, encoding="utf-8") as handle:
        return json.load(handle)


@dataclass(frozen=True)
class DrugMention:
    """One mention. `ingredient` is None for a class term, which applies to the whole class."""

    ingredient: Optional[str]
    classes: Tuple[str, ...]
    matched: str
    start: int
    end: int
    via: str
    negated: bool = False

    @property
    def rxcui(self) -> Optional[str]:
        return load_rules()["drugs"][self.ingredient]["rxcui"] if self.ingredient else None


@dataclass(frozen=True)
class ParsedDose:
    per_dose_mg: float
    doses_per_day: Optional[int]
    daily_mg: Optional[float]
    # True when no frequency was written, so the label's own frequency was assumed.
    frequency_assumed: bool
    text: str


@lru_cache(maxsize=1)
def _term_table() -> Tuple[re.Pattern, Dict[str, Tuple[str, ...]], Dict[str, str]]:
    rules = load_rules()
    table: Dict[str, Tuple[str, ...]] = {}
    tagged: Dict[str, str] = {}

    def add(term: str, target: Tuple[str, ...], via: str) -> None:
        key = term.casefold()
        table[key] = tuple(dict.fromkeys(table.get(key, ()) + target)) if via == "brand" else target
        tagged[key] = via

    for term, klass in rules["class_terms"].items():
        add(term, ("class:" + klass,), "class")
    for name, drug in rules["drugs"].items():
        add(name, (name,), "generic")
        for brand in drug["brands"]:
            add(brand, (name,), "brand")
    for alias, name in rules["name_aliases"].items():
        add(alias, (name,), "alias")
    for regimen, members in rules["regimens"].items():
        add(regimen, tuple(members), "regimen")

    alternatives = "|".join(re.escape(term).replace(r"\ ", r"\s+") for term in sorted(table, key=len, reverse=True))
    pattern = re.compile(rf"(?<![\w-])(?:{alternatives})(?![\w])", re.IGNORECASE)
    return pattern, table, tagged


def _is_negated(text: str, start: int, end: int) -> bool:
    clause_start = max(text.rfind(mark, 0, start) for mark in (";", ".", ":", " but ", " however ")) + 1
    before = text[clause_start:start]
    after = text[end:end + 60]
    return bool(_NEGATION_BEFORE.search(before) or _NEGATION_AFTER.search(after) or _REACTION_BEFORE.search(before) or _REACTION_AFTER.search(after))


def find_drugs(text: Optional[str]) -> List[DrugMention]:
    """Returns every drug or class mentioned, in order. Regimens become one mention per ingredient."""
    if not text:
        return []
    rules = load_rules()
    pattern, table, tagged = _term_table()
    mentions: List[DrugMention] = []
    for match in pattern.finditer(text):
        term = re.sub(r"\s+", " ", match.group(0)).casefold()
        negated = _is_negated(text, match.start(), match.end())
        for target in table[term]:
            if target.startswith("class:"):
                mentions.append(DrugMention(None, (target[6:],), match.group(0), match.start(), match.end(), "class", negated))
            else:
                mentions.append(DrugMention(target, tuple(rules["drugs"][target]["classes"]), match.group(0), match.start(), match.end(), tagged[term], negated))
    return mentions


def recommended(mentions: List[DrugMention]) -> List[DrugMention]:
    return [m for m in mentions if not m.negated]


def unrecognised_drug_names(text: Optional[str]) -> List[str]:
    """Names that look like targeted drugs but have no rules. The gate cannot vouch for these."""
    if not text:
        return []
    pattern = _term_table()[0]
    remainder = pattern.sub(" ", text)
    return sorted({m.group(0).lower() for m in _unknown_drug_suffix().finditer(remainder)})


def _dose_segment(text: str, mention: DrugMention, mentions: List[DrugMention]) -> Tuple[str, str]:
    """The text after this drug and before the next one, plus the short text straight before the name."""
    later = [m.start for m in mentions if m.start >= mention.end]
    earlier = [m.end for m in mentions if m.end <= mention.start]
    end = min(later) if later else len(text)
    # A partner drug with no rules still owns its dose, so 'X 80 mg + Unknowntinib 300 mg' is not 300 mg of X.
    unknown = next((m for m in _unknown_drug_suffix().finditer(text, mention.end, end)), None)
    if unknown:
        end = unknown.start()
        separator = None
        for separator in re.finditer(r"\+|;|,|\bplus\b|\band\b|\bwith\b", text[mention.end:end], re.IGNORECASE):
            pass
        if separator:
            end = mention.end + separator.start()
    start = max(earlier) if earlier else 0
    return text[mention.end:end], text[start:mention.start][-20:]


def parse_dose(text: str, mention: DrugMention, mentions: List[DrugMention]) -> Optional[ParsedDose]:
    """Reads the highest flat dose written for this drug. Doses per m2 or kg have no flat cap and are skipped."""
    after, before = _dose_segment(text, mention, mentions)
    prefix = _AMOUNT.search(before) if re.search(r"\b(?:mg|g|mcg)\s*(?:of\s+)?$", before, re.IGNORECASE) else None
    # '300 mg (two 150 mg tablets)' restates the same dose, so an amount in brackets after a dose is dropped.
    candidates: List[re.Match] = []
    for amount in _AMOUNT.finditer(after):
        in_brackets = after[:amount.start()].count("(") > after[:amount.start()].count(")")
        if not (in_brackets and candidates):
            candidates.append(amount)
    if prefix:
        candidates.insert(0, prefix)

    best: Optional[ParsedDose] = None
    for index, amount in enumerate(candidates):
        per = (amount.group("per") or "").lower().replace(" ", "")
        if any(unit in per for unit in ("m2", "m²", "m^2", "kg")):
            continue
        source = before if amount is prefix else after
        value = float(amount.group("value").replace(",", ""))
        unit = amount.group("unit").lower()
        if unit in ("g", "gram", "grams"):
            value *= 1000.0
        elif unit in ("mcg", "µg", "ug", "microgram", "micrograms"):
            value /= 1000.0
        count = amount.group("count")
        if count:
            value *= _WORD_COUNTS.get(count.lower(), int(count) if count.isdigit() else 1)

        window = source[amount.end():amount.end() + 40] if amount is not prefix else after[:40]
        next_amount = candidates[index + 1].start() if index + 1 < len(candidates) and amount is not prefix else None
        if next_amount is not None:
            window = source[amount.end():next_amount]
        if "day" in per or per.endswith("/d"):
            dose = ParsedDose(value, None, value, False, amount.group(0))
        else:
            frequency = next((n for pattern, n in _FREQUENCIES if pattern.search(window)), None)
            if frequency is None and _INTERVAL_WEEKS.search(window):
                dose = ParsedDose(value, None, None, False, amount.group(0))
            elif frequency is None:
                dose = ParsedDose(value, None, None, True, amount.group(0))
            else:
                dose = ParsedDose(value, frequency, value * frequency, False, amount.group(0))
        if best is None or (dose.daily_mg or dose.per_dose_mg) > (best.daily_mg or best.per_dose_mg):
            best = dose
    return best
