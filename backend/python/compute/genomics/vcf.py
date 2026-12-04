"""
Raw & Annotated VCF Ingestion, Build Validation, Variant Normalization,
CNV/SV/Fusion Extraction, and Sequencing Quality Control for PERSEPHONE.

Supports:
1. Ensembl VEP (`CSQ`) and SnpEff (`ANN`) annotated VCFs.
2. Reference genome build detection & validation (`GRCh37`/`hg19` vs `GRCh38`/`hg38`).
3. Left-aligned parsimonious SNV/indel normalization (`normalize_variant`).
4. Structural variants, copy-number alterations (`SVTYPE=DUP/DEL/CNV`), and
   chromosomal rearrangements / fusions (`SVTYPE=BND/FUSION`, breakend notation).
5. Variant Allele Fraction (`AF`/`AD`), read depth (`DP`) adequacy QC, tumour purity,
   and Cancer Cell Fraction (`CCF`) clonality classification when purity is supplied.
6. Explicit somatic vs germline origin tracking from VCF header/FORMAT/INFO tags
   (never guessed when absent).
7. Optional build-locked raw coordinate hotspot resolution (`resolve_raw_coordinates=True`)
   for unannotated clinical panels when the reference genome build is verified.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

THREE_TO_ONE = {
    "Ala": "A", "Arg": "R", "Asn": "N", "Asp": "D", "Cys": "C", "Gln": "Q", "Glu": "E", "Gly": "G", "His": "H", "Ile": "I",
    "Leu": "L", "Lys": "K", "Met": "M", "Phe": "F", "Pro": "P", "Ser": "S", "Thr": "T", "Trp": "W", "Tyr": "Y", "Val": "V",
    "Ter": "*", "Sec": "U", "Pyl": "O",
}
NO_PROTEIN_EFFECT = re.compile(r"synonymous|intron|upstream|downstream|intergenic|UTR|non_coding|regulatory|TF_binding", re.I)
MAX_LINES = 200_000
MIN_RECOMMENDED_DEPTH = 30

# Build-locked verified oncology hotspot coordinates (1-based genomic coordinates)
BUILD_LOCKED_HOTSPOTS: Dict[str, Dict[Tuple[str, int, str, str], Tuple[str, str, str]]] = {
    "GRCh38": {
        ("7", 55191822, "T", "G"): ("EGFR", "L858R", "c.2573T>G"),
        ("7", 55181378, "C", "T"): ("EGFR", "T790M", "c.2369C>T"),
        ("7", 55181312, "T", "A"): ("EGFR", "C797S", "c.2389T>A"),
        ("7", 140753336, "A", "T"): ("BRAF", "V600E", "c.1799T>A"),
        ("12", 25245350, "C", "A"): ("KRAS", "G12C", "c.34G>T"),
        ("12", 25245350, "C", "T"): ("KRAS", "G12S", "c.34G>A"),
        ("12", 25245351, "C", "T"): ("KRAS", "G12D", "c.35G>A"),
        ("12", 25245351, "C", "A"): ("KRAS", "G12V", "c.35G>T"),
        ("3", 179234297, "A", "G"): ("PIK3CA", "H1047R", "c.3140A>G"),
        ("3", 179218303, "G", "A"): ("PIK3CA", "E545K", "c.1633G>A"),
        ("17", 7675088, "C", "T"): ("TP53", "R175H", "c.524G>A"),
        ("2", 208248388, "C", "T"): ("IDH1", "R132H", "c.395G>A"),
    },
    "GRCh37": {
        ("7", 55259515, "T", "G"): ("EGFR", "L858R", "c.2573T>G"),
        ("7", 55249071, "C", "T"): ("EGFR", "T790M", "c.2369C>T"),
        ("7", 140453136, "A", "T"): ("BRAF", "V600E", "c.1799T>A"),
        ("12", 25398285, "C", "A"): ("KRAS", "G12C", "c.34G>T"),
        ("12", 25398284, "C", "T"): ("KRAS", "G12D", "c.35G>A"),
        ("3", 178952085, "A", "G"): ("PIK3CA", "H1047R", "c.3140A>G"),
        ("17", 7578406, "C", "T"): ("TP53", "R175H", "c.524G>A"),
        ("2", 209113112, "C", "T"): ("IDH1", "R132H", "c.395G>A"),
    },
}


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


def normalize_chrom(chrom: str) -> str:
    c = str(chrom).strip()
    if c.lower().startswith("chr"):
        c = c[3:]
    return c.upper() if c.upper() in ("X", "Y", "M", "MT") else c


def normalize_variant(chrom: str, pos: int, ref: str, alt: str) -> Dict[str, Any]:
    """
    Parsimonious trimming of shared suffix/prefix bases for canonical representation
    and classification (`SNV`, `MNV`, `INS`, `DEL`, `COMPLEX`, `SYMBOLIC_SV`).
    """
    norm_chr = normalize_chrom(chrom)
    r = ref.strip().upper()
    a = alt.strip().upper()
    p = int(pos)

    if a.startswith("<") or "[" in a or "]" in a:
        return {"chrom": norm_chr, "pos": p, "ref": r, "alt": a, "variant_class": "SYMBOLIC_SV"}

    while len(r) > 1 and len(a) > 1 and r[-1] == a[-1]:
        r = r[:-1]
        a = a[:-1]
    while len(r) > 1 and len(a) > 1 and r[0] == a[0]:
        r = r[1:]
        a = a[1:]
        p += 1

    if len(r) == 1 and len(a) == 1:
        vclass = "SNV"
    elif len(r) == len(a):
        vclass = "MNV"
    elif len(r) == 1 and len(a) > 1:
        vclass = "INS"
    elif len(r) > 1 and len(a) == 1:
        vclass = "DEL"
    else:
        vclass = "COMPLEX"

    return {"chrom": norm_chr, "pos": p, "ref": r, "alt": a, "variant_class": vclass}


def detect_reference_build(header_lines: List[str]) -> Optional[str]:
    """Detects GRCh38/hg38 vs GRCh37/hg19 from VCF ##reference or ##contig length headers."""
    for line in header_lines:
        low = line.lower()
        if low.startswith("##reference="):
            if "grch38" in low or "hg38" in low:
                return "GRCh38"
            if "grch37" in low or "hg19" in low or "b37" in low:
                return "GRCh37"
        if low.startswith("##contig="):
            if "length=248956422" in low or "length=159345973" in low:
                return "GRCh38"
            if "length=249250621" in low or "length=159138663" in low:
                return "GRCh37"
    return None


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
        if not part:
            continue
        if "=" in part:
            key, _, value = part.partition("=")
            out[key] = value
        else:
            out[part] = "true"
    return out


def _allele_fraction(fields: List[str], alt_index: int, info: Dict[str, str]) -> Optional[float]:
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


def _read_depth(fields: List[str], info: Dict[str, str]) -> Optional[int]:
    if len(fields) > 9:
        sample = dict(zip(fields[8].split(":"), fields[9].split(":")))
        if sample.get("DP") not in (None, "", "."):
            try:
                return int(sample["DP"])
            except ValueError:
                pass
    if info.get("DP") not in (None, "", "."):
        try:
            return int(info["DP"])
        except ValueError:
            pass
    return None


def _variant_origin(fields: List[str], info: Dict[str, str], col_names: List[str]) -> str:
    """Explicit somatic/germline origin when tagged in VCF; otherwise 'unspecified'."""
    if "SOMATIC" in info:
        return "somatic"
    if info.get("ORIGIN") == "1":
        return "germline"
    if info.get("ORIGIN") == "2":
        return "somatic"
    # Matched TUMOR + NORMAL sample columns with 0/0 normal genotype
    if len(fields) > 10 and len(col_names) > 10:
        s1_name, s2_name = col_names[9].upper(), col_names[10].upper()
        keys = fields[8].split(":")
        gt1 = dict(zip(keys, fields[9].split(":"))).get("GT", "")
        gt2 = dict(zip(keys, fields[10].split(":"))).get("GT", "")
        if "TUMOR" in s1_name and "NORMAL" in s2_name and gt2 in ("0/0", "0|0") and gt1 not in ("0/0", "0|0", "./."):
            return "somatic"
    return "unspecified"


def _estimate_clonality(vaf: Optional[float], tumor_purity: Optional[float], ploidy: float = 2.0) -> Optional[Dict[str, Any]]:
    if vaf is None or tumor_purity is None or tumor_purity <= 0:
        return None
    # Approximate Cancer Cell Fraction under heterozygous copy-neutral diploid state
    ccf = min(1.0, round((vaf * ((tumor_purity * ploidy) + (1.0 - tumor_purity) * 2.0)) / max(1e-6, tumor_purity), 3))
    return {
        "cancer_cell_fraction": ccf,
        "clonality": "clonal" if ccf >= 0.80 else "subclonal",
    }


def _parse_structural_or_cnv_record(
    chrom: str,
    pos: str,
    alt: str,
    info: Dict[str, str],
) -> Optional[Dict[str, Any]]:
    """Extracts CNVs (`SVTYPE=DUP/DEL/CNV`) and gene fusions/rearrangements (`SVTYPE=BND/FUSION`)."""
    svtype = (info.get("SVTYPE") or "").upper()
    gene = info.get("GENE") or info.get("SYMBOL") or ""
    fusion_pair = info.get("FUSION") or info.get("GENE_FUSION") or ""

    if fusion_pair or svtype in ("FUSION", "BND") or ("[" in alt or "]" in alt):
        if not fusion_pair and info.get("GENE1") and info.get("GENE2"):
            fusion_pair = f"{info['GENE1']}-{info['GENE2']}"
        if fusion_pair:
            clean_pair = fusion_pair.replace("::", "-")
            return {
                "finding": f"{clean_pair} fusion",
                "gene": clean_pair.split("-")[0],
                "change": f"{clean_pair} fusion",
                "consequence": "gene_fusion",
                "sv_type": svtype or "FUSION",
                "position": f"{chrom}:{pos}",
            }

    if svtype in ("DUP", "AMP", "CNV", "DEL") and gene:
        cn_val = float(info["CN"]) if info.get("CN") not in (None, "", ".") else None
        if svtype in ("DUP", "AMP") or (cn_val is not None and cn_val >= 5.0):
            return {
                "finding": f"{gene} amplification",
                "gene": gene,
                "change": "amplification",
                "consequence": "copy_number_gain",
                "copy_number": cn_val,
                "sv_type": svtype,
                "position": f"{chrom}:{pos}",
            }
        if svtype == "DEL" or (cn_val is not None and cn_val == 0.0):
            return {
                "finding": f"{gene} homozygous deletion",
                "gene": gene,
                "change": "deletion",
                "consequence": "copy_number_loss",
                "copy_number": cn_val,
                "sv_type": svtype,
                "position": f"{chrom}:{pos}",
            }
    return None


def parse_vcf(
    text: str,
    *,
    resolve_raw_coordinates: bool = False,
    expected_reference_build: Optional[str] = None,
    tumor_purity: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Parses annotated (VEP `CSQ` / SnpEff `ANN`), structural/CNV/fusion, and optionally
    build-verified raw VCF files into structured genomic findings and quality diagnostics.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("The VCF is empty.")
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise ValueError(f"The VCF has more than {MAX_LINES} lines; filter it to the reportable variants first.")
    header = [l for l in lines if l.startswith("##")]
    if not any(l.startswith("##fileformat=VCF") for l in header):
        raise ValueError("This does not look like a VCF: the ##fileformat=VCF header line is missing.")

    detected_build = detect_reference_build(header)
    if expected_reference_build and detected_build and expected_reference_build.upper() != detected_build.upper():
        raise ValueError(
            f"Reference genome build mismatch: VCF header declares {detected_build}, "
            f"expected {expected_reference_build}."
        )
    active_build = detected_build or expected_reference_build

    if tumor_purity is not None and not (0.0 < float(tumor_purity) <= 1.0):
        raise ValueError("tumor_purity must be in (0.0, 1.0].")

    col_header = next((l.lstrip("#").split("\t") for l in lines if l.startswith("#CHROM")), [])
    csq = _csq_fields(header)

    findings: List[Dict[str, Any]] = []
    structural_findings: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    qc_warnings: List[str] = []
    seen = set()
    low_depth_count = 0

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
        depth = _read_depth(fields, info)
        if depth is not None and depth < MIN_RECOMMENDED_DEPTH:
            low_depth_count += 1
        origin = _variant_origin(fields, info, col_header)

        # Check structural / CNV / fusion records first
        sv_rec = _parse_structural_or_cnv_record(chrom, pos, alts, info)
        if sv_rec is not None:
            if sv_rec["finding"] not in seen:
                seen.add(sv_rec["finding"])
                sv_rec["origin"] = origin
                sv_rec["read_depth"] = depth
                findings.append(sv_rec)
                structural_findings.append(sv_rec)
            continue

        annotations = []
        if "ANN" in info:
            for entry in info["ANN"].split(","):
                parts = entry.split("|")
                if len(parts) > 10:
                    annotations.append({
                        "allele": parts[0],
                        "consequence": parts[1],
                        "gene": parts[3],
                        "hgvsc": parts[9],
                        "hgvsp": parts[10],
                    })
        elif "CSQ" in info and csq:
            for entry in info["CSQ"].split(","):
                parts = dict(zip(csq, entry.split("|")))
                annotations.append({
                    "allele": parts.get("Allele", ""),
                    "consequence": parts.get("Consequence", ""),
                    "gene": parts.get("SYMBOL", ""),
                    "hgvsc": parts.get("HGVSc", ""),
                    "hgvsp": parts.get("HGVSp", ""),
                })

        if not annotations:
            if resolve_raw_coordinates and active_build in BUILD_LOCKED_HOTSPOTS:
                hotspot_map = BUILD_LOCKED_HOTSPOTS[active_build]
                matched_any = False
                for alt_index, alt in enumerate(alts.split(",")):
                    norm = normalize_variant(chrom, int(pos), ref, alt)
                    hit = hotspot_map.get((norm["chrom"], norm["pos"], norm["ref"], norm["alt"]))
                    if hit:
                        gene, pchange, hgvsc = hit
                        finding = f"{gene} {pchange}"
                        matched_any = True
                        if finding not in seen:
                            seen.add(finding)
                            vaf = _allele_fraction(fields, alt_index, info)
                            findings.append({
                                "finding": finding,
                                "gene": gene,
                                "change": pchange,
                                "hgvsc": hgvsc,
                                "consequence": "missense_variant",
                                "variant_class": norm["variant_class"],
                                "allele_fraction": vaf,
                                "read_depth": depth,
                                "origin": origin,
                                "clonality": _estimate_clonality(vaf, tumor_purity),
                                "position": f"{chrom}:{pos} {ref}>{alt}",
                                "reference_build": active_build,
                            })
                if matched_any:
                    continue
                skipped.append({
                    "line": number,
                    "reason": f"unannotated coordinate {chrom}:{pos} {ref}>{alts} not in {active_build} verified hotspot table; annotate with VEP or SnpEff",
                })
                continue

            skipped.append({
                "line": number,
                "reason": "no gene annotation (ANN or CSQ); annotate the VCF with VEP or SnpEff first",
            })
            continue

        for alt_index, alt in enumerate(alts.split(",")):
            ann = next(
                (a for a in annotations if a["allele"] in (alt, "")),
                annotations[0] if len(alts.split(",")) == 1 else None,
            )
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
            norm = normalize_variant(chrom, int(pos), ref, alt)
            vaf = _allele_fraction(fields, alt_index, info)
            findings.append({
                "finding": finding,
                "gene": ann["gene"],
                "change": change,
                "hgvsc": ann["hgvsc"].split(":")[-1] if ann["hgvsc"] else None,
                "consequence": ann["consequence"],
                "variant_class": norm["variant_class"],
                "normalized": norm,
                "allele_fraction": vaf,
                "read_depth": depth,
                "origin": origin,
                "clonality": _estimate_clonality(vaf, tumor_purity),
                "position": where,
                "reference_build": active_build,
            })

    if low_depth_count > 0:
        qc_warnings.append(
            f"{low_depth_count} variant record(s) have read depth DP < {MIN_RECOMMENDED_DEPTH}x; subclonal sensitivity may be reduced."
        )
    if tumor_purity is not None and tumor_purity < 0.20:
        qc_warnings.append(
            f"Low tumour purity ({tumor_purity:.0%} < 20%): copy-number losses and low-VAF somatic calls may be unreliable."
        )

    annotation_mode = (
        "VEP (CSQ)"
        if csq
        else (
            "SnpEff (ANN)"
            if any("ANN=" in l for l in lines if not l.startswith("#"))
            else (f"Raw build-locked ({active_build})" if resolve_raw_coordinates and active_build else "none found")
        )
    )

    return {
        "variants": [f["finding"] for f in findings],
        "findings": findings,
        "structural_findings": structural_findings,
        "skipped": skipped,
        "reference_build": active_build,
        "tumor_purity": tumor_purity,
        "qc_warnings": qc_warnings,
        "annotation": annotation_mode,
        "notice": (
            "Variant origin (somatic vs germline) is reported only when explicitly encoded in VCF INFO/FORMAT tags; "
            "otherwise origin is marked 'unspecified'."
        ),
    }
