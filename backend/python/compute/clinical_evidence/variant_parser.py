"""
backend/python/compute/clinical_evidence/variant_parser.py

Turns free-text genomic results into structured findings: gene, alteration, status and zygosity. The
gate reads these instead of searching for a gene name, because "EGFR wild-type" and "BRCA1 VUS" both
contain the gene name and neither supports a targeted drug.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

PRESENT = "present"
ABSENT = "absent"
UNKNOWN = "unknown"

# Biomarkers are treated as genes so that one lookup covers both.
MSI = "MSI"
HRD = "HRD"
HER2 = "ERBB2"
RAS_GENES = ("KRAS", "NRAS")

GENES = (
    "ABL1 AKT1 ALK APC AR ARID1A ATM ATR BAP1 BARD1 BRAF BRCA1 BRCA2 BRIP1 CCND1 CDH1 CDK12 CDK4 CDKN2A CHEK1 CHEK2 CTNNB1 "
    "DNMT3A DPYD EGFR ERBB2 ERBB3 ESR1 EZH2 FANCA FANCL FBXW7 FGFR1 FGFR2 FGFR3 FLT3 GNA11 GNAQ GNAS HRAS IDH1 IDH2 JAK2 KIT "
    "KRAS MAP2K1 MDM2 MEN1 MET MLH1 MSH2 MSH6 MYB MYC NF1 NOTCH1 NPM1 NRAS NRG1 NTRK NTRK1 NTRK2 NTRK3 PALB2 PBRM1 PDGFRA PIK3CA "
    "PMS2 POLE PTEN RAD51B RAD51C RAD51D RAD54L RB1 RET ROS1 SETD2 SF3B1 SMAD4 SMARCA4 STK11 TERT TP53 TSC1 TSC2 UGT1A1 VHL"
).split()

# Alterations that name their gene on their own. G12C does not: it occurs in KRAS and NRAS.
GENE_FROM_ALTERATION = (
    (re.compile(r"\bL858R\b"), "EGFR"),
    (re.compile(r"\bT790M\b"), "EGFR"),
    (re.compile(r"\bC797S\b"), "EGFR"),
    (re.compile(r"\bE746_A750DEL\b"), "EGFR"),
    (re.compile(r"\bEXON\s*(?:19|21)\b"), "EGFR"),
    (re.compile(r"\bV600[EKDR]?\b"), "BRAF"),
)

EXON_19_DELETION = "EXON19DEL"
EXON_20_INSERTION = "EXON20INS"
EXON_14_SKIPPING = "EXON14SKIP"

_NEGATIVE = re.compile(
    r"\b(?:WILD[\s-]?TYPE|WT|NEGATIVE|NEG|NOT\s+DETECTED|NONE\s+DETECTED|UNDETECTED|ABSENT|NON[\s-]?MUTATED|UNMUTATED|NON[\s-]?AMPLIFIED|NOT\s+AMPLIFIED)\b"
    r"|\bNO\s+(?:[A-Z0-9/-]+\s+){0,6}?(?:MUTATIONS?|ALTERATIONS?|VARIANTS?|ABERRATIONS?|AMPLIFICATION|FUSION|REARRANGEMENT)\b"
    r"|\bWITHOUT\s+(?:[A-Z0-9/-]+\s+){0,6}?(?:MUTATIONS?|ALTERATIONS?|VARIANTS?|ABERRATIONS?|AMPLIFICATION|FUSION|REARRANGEMENT)\b"
    r"|\bNEGATIVE\s+FOR\b|(?<=[A-Z0-9])\s*-\s*$"
)
_UNKNOWN = re.compile(
    r"\b(?:PENDING|NOT\s+TESTED|UNTESTED|UNKNOWN|NOT\s+DONE|NOT\s+PERFORMED|NOT\s+EVALUATED|NOT\s+ASSESSED|AWAITED|AWAITING|EQUIVOCAL|"
    r"INDETERMINATE|INCONCLUSIVE|QNS|INSUFFICIENT|ASSAY\s+FAILED|FAILED\s+ASSAY|TEST\s+FAILED)\b"
)
_NOT_ACTIONABLE = re.compile(
    r"\b(?:VUS|UNCERTAIN\s+SIGNIFICANCE|UNKNOWN\s+SIGNIFICANCE|LIKELY\s+BENIGN|BENIGN|POLYMORPHISM|SYNONYMOUS|SILENT)\b"
)
_PROTEIN_CHANGE = re.compile(r"\b(?:P\.)?([A-Z]\d{1,4}(?:[A-Z]|\*|FS|DEL|DUP|INS)(?:\*?\d*)?)(?![A-Z0-9])")
_CODON_ONLY = re.compile(r"\b([A-Z]\d{2,4})\b")
_CDNA_CHANGE = re.compile(r"\bC\.\d[\w+*>_-]*")
_ALTERATION_WORDS = (
    (re.compile(r"\bAMP(?:LIFI(?:ED|CATION))?\b"), "AMPLIFICATION"),
    (re.compile(r"\b(?:FUSIONS?|REARRANGE(?:D|MENT)|TRANSLOCATION)\b"), "FUSION"),
    (re.compile(r"\bHYPERMETHYLATION\b"), "HYPERMETHYLATION"),
    (re.compile(r"\b(?:LOSS(?:\s+OF\s+FUNCTION)?|LOF|BIALLELIC\s+DELETION|HOMOZYGOUS\s+DELETION|DELETERIOUS|TRUNCATING|FRAMESHIFT|NONSENSE)\b"), "LOSS"),
    (re.compile(r"\b(?:OVEREXPRESS(?:ED|ION)|POSITIVE|POS)\b|\+"), "POSITIVE"),
    (re.compile(r"\b(?:MUTATION|MUTATED|MUTANT|PATHOGENIC|ALTERATION|ALTERED|VARIANT)S?\b"), "MUTATION"),
)
_GENE_OR_ALIAS = re.compile(
    r"(?<![A-Z0-9_*.])("
    + "|".join(sorted(GENES + ["HER2", "HER-2", "RAS"], key=len, reverse=True))
    + r")(?![A-Z0-9*])"
)


@dataclass(frozen=True)
class VariantFinding:
    gene: str
    alteration: Optional[str]
    status: str
    zygosity: Optional[str]
    actionable: bool
    origin: str
    raw: str


def _normalised(text: str) -> str:
    upper = str(text).upper().replace("‐", "-").replace("‑", "-").replace("–", "-").replace("HER2/NEU", "HER2")
    return re.sub(r"\s+", " ", upper).strip()


def _zygosity(text: str) -> Optional[str]:
    if re.search(r"COMPOUND\s+HET|BIALLELIC|DIPLOTYPE", text):
        return "compound_heterozygous"
    if re.search(r"HOMOZYG", text):
        return "homozygous"
    if re.search(r"HETEROZYG|MONOALLELIC", text):
        return "heterozygous"
    return None


def _alteration(clause: str) -> Optional[str]:
    if re.search(r"\bEXON\s*19\b", clause) or "E746_A750DEL" in clause:
        return EXON_19_DELETION
    if re.search(r"\bEXON\s*20\b", clause) and re.search(r"\bINS", clause):
        return EXON_20_INSERTION
    if re.search(r"\bEXON\s*14\b", clause):
        return EXON_14_SKIPPING
    if re.search(r"\bEXON\s*21\b", clause) and "L861Q" not in clause:
        return "L858R"
    protein = _PROTEIN_CHANGE.search(clause)
    if protein:
        return protein.group(1)
    cdna = _CDNA_CHANGE.search(clause)
    if cdna:
        return cdna.group(0)
    # A report may give only the codon, as in "BRAF V600".
    codon = _CODON_ONLY.search(clause)
    if codon:
        return codon.group(1)
    for pattern, name in _ALTERATION_WORDS:
        if pattern.search(clause):
            return name
    return None


def _status(clause: str) -> str:
    if _UNKNOWN.search(clause):
        return UNKNOWN
    if _NEGATIVE.search(clause):
        return ABSENT
    return PRESENT


def _expanded(gene: str) -> Tuple[str, ...]:
    if gene == "RAS":
        return RAS_GENES
    if gene in ("HER2", "HER-2"):
        return (HER2,)
    return (gene,)


def _biomarker_findings(clause: str, origin: str, raw: str) -> List[VariantFinding]:
    """Reads MSI, mismatch repair and HRD results. These read differently from gene results: MSS is a negative MSI."""
    found: List[VariantFinding] = []

    def add(gene: str, alteration: str, status: str) -> None:
        found.append(VariantFinding(gene, alteration, status, None, status == PRESENT, origin, raw))

    has_negation = bool(_NEGATIVE.search(clause))
    is_unknown = bool(_UNKNOWN.search(clause))
    if re.search(r"\bMSI[\s-]?H(?:IGH)?\b|MICROSATELLITE[\s-]INSTABILITY[\s-]HIGH|MICROSATELLITE\s+UNSTABLE|\bDMMR\b|MISMATCH[\s-]REPAIR[\s-]DEFICIEN", clause):
        add(MSI, "MSI-H", UNKNOWN if is_unknown else (ABSENT if has_negation else PRESENT))
    elif re.search(r"\bMSS\b|\bMSI[\s-]?L(?:OW)?\b|MICROSATELLITE[\s-]STABLE|\bPMMR\b|MISMATCH[\s-]REPAIR[\s-](?:PROFICIENT|INTACT)", clause):
        add(MSI, "MSS", ABSENT)
    elif re.search(r"\bMSI\b|\bMMR\b", clause) and is_unknown:
        add(MSI, "MSI-H", UNKNOWN)

    if re.search(r"\bHRD\b|HOMOLOGOUS\s+RECOMBINATION\s+DEFICIEN", clause):
        if is_unknown:
            add(HRD, "HRD", UNKNOWN)
        elif has_negation or re.search(r"HRD\s*-(?!\s*(?:POS|\+))", clause):
            add(HRD, "HRD", ABSENT)
        else:
            add(HRD, "HRD", PRESENT)
    elif re.search(r"\bHRP\b|HOMOLOGOUS\s+RECOMBINATION\s+PROFICIEN|HR[\s-]PROFICIEN", clause):
        add(HRD, "HRD", ABSENT)
    return found


def _gene_findings(part: str, carried_status: Optional[str], origin: str, raw: str) -> List[VariantFinding]:
    genes = [m.group(1) for m in _GENE_OR_ALIAS.finditer(part)]
    fusion = re.search(r"\b([A-Z0-9]{2,9})-([A-Z0-9]{2,9})\s+(?:FUSION|REARRANGEMENT|TRANSLOCATION)\b", part)
    if fusion:
        genes = [g for g in (fusion.group(1), fusion.group(2)) if g in GENES] or [f"{fusion.group(1)}-{fusion.group(2)}"]
    if not genes:
        genes = [gene for pattern, gene in GENE_FROM_ALTERATION if pattern.search(part)][:1]
    if not genes:
        return []
    status = carried_status or _status(part)
    actionable = status == PRESENT and not _NOT_ACTIONABLE.search(part)
    alteration = _alteration(_GENE_OR_ALIAS.sub(" ", part) if not fusion else part)
    if fusion:
        alteration = "FUSION"
    findings: List[VariantFinding] = []
    for name in genes:
        for gene in _expanded(name):
            findings.append(VariantFinding(gene, alteration, status, _zygosity(part), actionable, origin, raw))
    return findings


def _her2_score_as_status(text: str) -> str:
    """HER2 IHC 0, 1+ and low are not HER2-positive, and 2+ needs a reflex test."""
    text = re.sub(r"\b(HER-?2|ERBB2)[\s-]*(?:IHC\s*)?(?:0|1\+|LOW)(?![\d+])", "HER2 NEGATIVE", text)
    return re.sub(r"\b(HER-?2|ERBB2)[\s-]*(?:IHC\s*)?2\+", "HER2 EQUIVOCAL", text)


def parse_variant(text: str, origin: str = "somatic") -> List[VariantFinding]:
    """Reads one result, which may name several genes such as 'KRAS/NRAS wild-type' or 'EGFR L858R, ALK negative'."""
    raw = str(text)
    normalised = _her2_score_as_status(_normalised(raw))
    findings: List[VariantFinding] = []
    for clause in re.split(r"[;,]", normalised):
        clause = clause.strip()
        if not clause:
            continue
        findings.extend(_biomarker_findings(clause, origin, raw))
        if re.match(r"(?:NO|WITHOUT)\b", clause) or re.search(r"\bNEGATIVE\s+FOR\b", clause):
            for match in _GENE_OR_ALIAS.finditer(clause):
                for gene in _expanded(match.group(1)):
                    findings.append(VariantFinding(gene, None, ABSENT, None, False, origin, raw))
            continue
        # Split 'BRCA1 and BRCA2 wild-type' so a gene with no result of its own takes the next one's.
        parts = [p.strip() for p in re.split(r"\s+AND\s+|\s+OR\s+|(?<=[A-Z0-9])/(?=[A-Z])", clause) if p.strip()]
        carried: Optional[str] = None
        pending: List[VariantFinding] = []
        for index in range(len(parts) - 1, -1, -1):
            part = parts[index]
            bare_gene = bool(_GENE_OR_ALIAS.fullmatch(part))
            part_findings = _gene_findings(part, carried if bare_gene else None, origin, raw)
            if part_findings:
                carried = part_findings[0].status if part_findings[0].status != PRESENT or not bare_gene else carried
                pending = part_findings + pending
        findings.extend(pending)
    return findings


def parse_profile_variants(somatic: Iterable[str], germline: Iterable[str] = ()) -> List[VariantFinding]:
    findings: List[VariantFinding] = []
    for text in somatic:
        findings.extend(parse_variant(text, "somatic"))
    for text in germline:
        findings.extend(parse_variant(text, "germline"))
    return findings


def matches(finding: VariantFinding, alterations: Optional[Iterable[str]]) -> bool:
    if alterations is None:
        return True
    wanted = list(alterations)
    return any(finding.alteration == a or (a.endswith("*") and (finding.alteration or "").startswith(a[:-1])) for a in wanted)


def status_of(findings: Iterable[VariantFinding], gene: str, alterations: Optional[Iterable[str]] = None) -> Optional[str]:
    """Returns the patient's status for a target, or None if no result mentions it. A detected, actionable result wins."""
    relevant = [f for f in findings if f.gene == gene]
    wanted = list(alterations) if alterations is not None else None
    if any(f.status == PRESENT and f.actionable and matches(f, wanted) for f in relevant):
        return PRESENT
    if any(f.status == UNKNOWN for f in relevant):
        return UNKNOWN
    if any(f.status == ABSENT for f in relevant):
        return ABSENT
    return None


def has_finding(findings: Iterable[VariantFinding], gene: str, alterations: Optional[Iterable[str]] = None) -> bool:
    return status_of(findings, gene, alterations) == PRESENT


# DPYD: CPIC gene activity values. A no-function allele scores 0 and a decreased-function allele 0.5, against 1 for normal.
_DPYD_ALLELES: Dict[str, Tuple[float, Tuple[str, ...]]] = {
    "*2A": (0.0, (r"\*2A\b", r"C\.1905\+1G>A", r"RS3918290\b", r"IVS14\+1G>A")),
    "*13": (0.0, (r"\*13\b", r"C\.1679T>G", r"RS55886062\b", r"I560S\b")),
    "c.2846A>T": (0.5, (r"C\.2846A>T", r"RS67376798\b", r"D949V\b")),
    "HapB3": (0.5, (r"HAPB3\b", r"C\.1129-5923C>G", r"C\.1236G>A", r"RS75017182\b", r"RS56038477\b")),
}


@dataclass(frozen=True)
class DpydResult:
    has_result: bool
    activity_score: Optional[float]
    # True when a variant is reported but the score cannot be worked out from what was written.
    unresolved: bool
    detail: str


def dpyd_result(texts: Iterable[str]) -> DpydResult:
    """Works out the CPIC DPYD activity score. The same allele repeated across records counts once."""
    relevant = [t for t in (_normalised(x) for x in texts) if "DPYD" in t or "DPD" in t or re.search(r"RS3918290|RS55886062|RS67376798|RS75017182|HAPB3", t)]
    if not relevant:
        return DpydResult(False, None, False, "No DPYD result on record.")

    copies: Dict[str, int] = {}
    zygosity_missing = False
    for text in relevant:
        named = [allele for allele, (_, patterns) in _DPYD_ALLELES.items() if any(re.search(p, text) for p in patterns)]
        zygosity = _zygosity(text)
        is_pair = len(named) == 1 and re.search(r"\*2A\s*/\s*\*2A|\*13\s*/\s*\*13", text)
        for allele in named:
            count = 2 if (zygosity == "homozygous" or is_pair) and len(named) == 1 else 1
            copies[allele] = max(copies.get(allele, 0), count)
        if len(named) == 1 and zygosity is None and not is_pair:
            zygosity_missing = True

    explicit = next((m for m in (re.search(r"ACTIVITY\s+SCORE\D{0,10}(\d(?:\.\d)?)", t) for t in relevant) if m), None)
    if explicit:
        score = float(explicit.group(1))
        return DpydResult(True, score, False, f"DPYD activity score {score:g} as reported.")

    if copies:
        if sum(copies.values()) > 2:
            return DpydResult(True, None, True, f"More than two DPYD alleles reported ({', '.join(copies)}), so phase needs review.")
        if zygosity_missing and sum(copies.values()) == 1 and not any(
            re.search(r"INTERMEDIATE\s+METABOLI[SZ]ER", t) for t in relevant
        ):
            return DpydResult(True, None, True, f"DPYD {next(iter(copies))} reported without zygosity, so the activity score cannot be worked out.")
        lost = sum((1.0 - _DPYD_ALLELES[allele][0]) * count for allele, count in copies.items())
        score = 2.0 - lost
        alleles = ", ".join(f"{allele} x{count}" for allele, count in copies.items())
        return DpydResult(True, score, False, f"DPYD {alleles}: activity score {score:g}.")

    joined = " ".join(relevant)
    if re.search(r"POOR\s+METABOLI[SZ]ER|COMPLETE\s+(?:DPYD|DPD)\s+DEFICIEN|HOMOZYGOUS", joined):
        return DpydResult(True, 0.0, False, "DPYD poor metabolizer or complete deficiency as reported.")
    if re.search(r"INTERMEDIATE\s+METABOLI[SZ]ER|PARTIAL\s+(?:DPYD|DPD)\s+DEFICIEN|HETEROZYGOUS", joined):
        return DpydResult(True, 1.0, False, "DPYD intermediate metabolizer or partial deficiency as reported, treated as activity score 1.")
    if re.search(r"NORMAL\s+METABOLI[SZ]ER|WILD[\s-]?TYPE|NO\s+(?:DPYD\s+)?(?:VARIANT|MUTATION)|NEGATIVE|\*1/\*1", joined):
        return DpydResult(True, 2.0, False, "DPYD normal as reported.")
    if _UNKNOWN.search(joined):
        return DpydResult(False, None, False, "DPYD result pending or not tested.")
    return DpydResult(True, None, True, "A DPYD variant is reported without a named allele, so it needs interpretation.")


def ugt1a1_reduced(texts: Iterable[str]) -> bool:
    """True for *28/*28, *6/*6, *6/*28 or a stated homozygous *28 or *6, the genotypes the irinotecan label names."""
    for text in (_normalised(x) for x in texts):
        if "UGT1A1" not in text:
            continue
        if re.search(r"\*(?:28|6)\s*/\s*\*(?:28|6)\b", text):
            return True
        if re.search(r"\*(?:28|6)\b", text) and re.search(r"HOMOZYG|COMPOUND\s+HET", text):
            return True
        if re.search(r"POOR\s+METABOLI[SZ]ER", text):
            return True
    return False


def pd_l1_tps(texts: Iterable[str]) -> Optional[float]:
    for text in (_normalised(x) for x in texts):
        match = re.search(r"(?:PD-?L1|TPS)[^%]{0,20}?(\d{1,3})\s*%", text)
        if match:
            return float(match.group(1))
    return None
