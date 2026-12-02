"""
Reads an annotated VCF into gene-level findings, such as "EGFR L858R", that the rest of PERSEPHONE reads.

A VCF line gives a position and bases. Which gene and protein change that is depends on a transcript annotation,
so this reads files already annotated by Ensembl VEP (the CSQ field) or SnpEff (the ANN field), and does not guess
from positions. Every line that is not used is reported with the reason. Nothing is inferred about whether a
variant is somatic or germline; the person loading the file decides that.
"""
import re
from typing import Dict, List, Optional

THREE_TO_ONE = {
    "Ala": "A", "Arg": "R", "Asn": "N", "Asp": "D", "Cys": "C", "Gln": "Q", "Glu": "E", "Gly": "G", "His": "H", "Ile": "I",
    "Leu": "L", "Lys": "K", "Met": "M", "Phe": "F", "Pro": "P", "Ser": "S", "Thr": "T", "Trp": "W", "Tyr": "Y", "Val": "V",
    "Ter": "*", "Sec": "U", "Pyl": "O",
}
# Consequences that change no protein and touch no splice site; they are left out of the findings.
NO_PROTEIN_EFFECT = re.compile(r"synonymous|intron|upstream|downstream|intergenic|UTR|non_coding|regulatory|TF_binding", re.I)
MAX_LINES = 200_000


def short_protein_change(hgvs_p: str) -> Optional[str]:
    """p.Leu858Arg -> L858R, p.Glu746_Ala750del -> E746_A750del. None when there is no protein change."""
    if not hgvs_p:
        return None
    change = hgvs_p.split(":")[-1].strip()
    if change.startswith("p."):
        change = change[2:]
    change = change.strip("()")
    if not change or change in ("=", "?") or change.endswith("="):
        return None
    return re.sub("|".join(THREE_TO_ONE), lambda m: THREE_TO_ONE[m.group(0)], change)


def _csq_fields(header_lines: List[str]) -> Optional[List[str]]:
    for line in header_lines:
        if line.startswith("##INFO=<ID=CSQ"):
            m = re.search(r"Format:\s*([^\">]+)", line)
            if m:
                return [f.strip() for f in m.group(1).split("|")]
    return None


def _info(info: str) -> Dict[str, str]:
    out = {}
    for part in info.split(";"):
        key, _, value = part.partition("=")
        out[key] = value
    return out


def _allele_fraction(fields: List[str], alt_index: int, info: Dict[str, str]) -> Optional[float]:
    """From the first sample's AF, or its AD (reference, alternates...), or INFO AF. None when none is given."""
    if len(fields) > 9:
        keys = fields[8].split(":")
        values = fields[9].split(":")
        sample = dict(zip(keys, values))
        try:
            if sample.get("AF") not in (None, "", "."):
                return round(float(sample["AF"].split(",")[alt_index]), 4)
            if sample.get("AD") not in (None, "", "."):
                depths = [int(x) for x in sample["AD"].split(",")]
                total = sum(depths)
                return round(depths[alt_index + 1] / total, 4) if total else None
        except (ValueError, IndexError):
            pass
    try:
        if info.get("AF") not in (None, "", "."):
            return round(float(info["AF"].split(",")[alt_index]), 4)
    except (ValueError, IndexError):
        pass
    return None


def parse_vcf(text: str) -> Dict[str, object]:
    """Findings, skipped lines with reasons, and counts."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("The VCF is empty.")
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise ValueError(f"The VCF has more than {MAX_LINES} lines; filter it to the reportable variants first.")
    header = [l for l in lines if l.startswith("##")]
    if not any(l.startswith("##fileformat=VCF") for l in header):
        raise ValueError("This does not look like a VCF: the ##fileformat=VCF header line is missing.")
    csq = _csq_fields(header)

    findings, skipped, seen = [], [], set()
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) < 8:
            skipped.append({"line": number, "reason": "fewer than 8 tab-separated columns"})
            continue
        chrom, pos, _, ref, alts, _, flt, info_text = fields[:8]
        if flt not in ("PASS", "."):
            skipped.append({"line": number, "reason": f"did not pass filters ({flt})"})
            continue
        info = _info(info_text)
        annotations = []
        if "ANN" in info:
            for entry in info["ANN"].split(","):
                parts = entry.split("|")
                if len(parts) > 10:
                    annotations.append({"allele": parts[0], "consequence": parts[1], "gene": parts[3], "hgvsc": parts[9], "hgvsp": parts[10]})
        elif "CSQ" in info and csq:
            for entry in info["CSQ"].split(","):
                parts = dict(zip(csq, entry.split("|")))
                annotations.append({"allele": parts.get("Allele", ""), "consequence": parts.get("Consequence", ""),
                                    "gene": parts.get("SYMBOL", ""), "hgvsc": parts.get("HGVSc", ""), "hgvsp": parts.get("HGVSp", "")})
        if not annotations:
            skipped.append({"line": number, "reason": "no gene annotation (ANN or CSQ); annotate the VCF with VEP or SnpEff first"})
            continue

        for alt_index, alt in enumerate(alts.split(",")):
            # The first annotation for this allele is the one the annotator ranked first (canonical or most severe).
            ann = next((a for a in annotations if a["allele"] in (alt, "")), annotations[0] if len(alts.split(",")) == 1 else None)
            where = f"{chrom}:{pos} {ref}>{alt}"
            if ann is None or not ann["gene"]:
                skipped.append({"line": number, "reason": f"{where}: no gene in the annotation"})
                continue
            if NO_PROTEIN_EFFECT.search(ann["consequence"]) and "splice" not in ann["consequence"].lower():
                skipped.append({"line": number, "reason": f"{where} in {ann['gene']}: {ann['consequence']}, no protein change"})
                continue
            change = short_protein_change(ann["hgvsp"])
            if not change and ann["hgvsc"]:
                change = ann["hgvsc"].split(":")[-1]
            if not change:
                skipped.append({"line": number, "reason": f"{where} in {ann['gene']}: no protein or coding change given"})
                continue
            finding = f"{ann['gene']} {change}"
            if finding in seen:
                continue
            seen.add(finding)
            findings.append({
                "finding": finding, "gene": ann["gene"], "change": change, "consequence": ann["consequence"],
                "allele_fraction": _allele_fraction(fields, alt_index, info), "position": where,
            })
    return {
        "variants": [f["finding"] for f in findings],
        "findings": findings,
        "skipped": skipped,
        "annotation": "VEP (CSQ)" if csq else ("SnpEff (ANN)" if any("ANN=" in l for l in lines if not l.startswith("#")) else "none found"),
        "notice": "Whether each variant is somatic or germline is not inferred from the file.",
    }
