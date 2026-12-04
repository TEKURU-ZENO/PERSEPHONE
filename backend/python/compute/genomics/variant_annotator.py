"""
PERSEPHONE Genomic Variant Annotator & Oncogenicity Classifier.

Enforces strict conceptual separation across four distinct biological dimensions:
1. Variant existence & nomenclature (`hgvsc`, `protein_change`, `alteration_type`)
2. Germline pathogenicity (ClinVar / ACMG Mendelian disease classification)
3. Somatic oncogenicity & functional effect (ClinGen/CGC/VICC: Oncogenic, Gain/Loss-of-function)
4. Clinical actionability (AMP/ASCO/CAP Tiers I-A..IV with disease context)

Resolves alterations by `(gene, hgvsc)` OR `(gene, protein_change / short_code)` and
cross-references the local OncoKB cancer gene list (`oncokb_cancer_genes.tsv`) when present.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.python.compute.genomics.vcf import short_protein_change

ROOT = Path(__file__).resolve().parents[4]
ONCOKB_TSV = ROOT / "data" / "tumor_intelligence" / "genomics" / "oncokb_cancer_genes.tsv"


@lru_cache(maxsize=1)
def _load_oncokb_gene_roles() -> Dict[str, str]:
    if not ONCOKB_TSV.is_file():
        return {}
    roles: Dict[str, str] = {}
    lines = ONCOKB_TSV.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines:
        return roles
    header = lines[0].split("\t")
    sym_idx = header.index("Hugo Symbol") if "Hugo Symbol" in header else 0
    type_idx = header.index("Gene Type") if "Gene Type" in header else -1
    for row in lines[1:]:
        parts = row.split("\t")
        if len(parts) > sym_idx:
            gene = parts[sym_idx].strip().upper()
            role = parts[type_idx].strip() if 0 <= type_idx < len(parts) else "Cancer Gene"
            roles[gene] = role
    return roles


class VariantAnnotator:
    """
    Annotates genomic variants across ClinVar germline ACMG, ClinGen/VICC somatic
    oncogenicity, and AMP/ASCO/CAP somatic actionability standards.
    """

    _CLINVAR_DB: Dict[Tuple[str, str], Dict[str, Any]] = {
        ("BRCA1", "c.1961delA"): {
            "variation_id": "VCV000055474",
            "variant_name": "BRCA1 c.1961delA (p.Glu654Glyfs*14)",
            "hgvsc": "c.1961delA",
            "protein_change": "p.Glu654Glyfs*14",
            "short_protein": "K654fs",
            "alteration_type": "frameshift",
            "functional_effect": "Loss-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Frameshift leading to Homologous Recombination Deficiency (HRD)",
            "germline_classification": "Pathogenic",
            "germline_disease": "Hereditary Breast and Ovarian Cancer syndrome",
            "gnomad_af": 0.00003,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved PARP inhibitors (olaparib, niraparib, rucaparib)",
            "somatic_disease": "High-grade serous ovarian carcinoma, breast, prostate, pancreatic cancer",
        },
        ("BRCA1", "c.5266dupC"): {
            "variation_id": "VCV000017677",
            "variant_name": "BRCA1 c.5266dupC (p.Gln1756Profs*74)",
            "hgvsc": "c.5266dupC",
            "protein_change": "p.Gln1756Profs*74",
            "short_protein": "Q1756fs",
            "alteration_type": "frameshift",
            "functional_effect": "Loss-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "BRCT domain frameshift truncating BRCA1 homologous recombination repair",
            "germline_classification": "Pathogenic",
            "germline_disease": "Hereditary Breast and Ovarian Cancer syndrome",
            "gnomad_af": 0.00021,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved PARP inhibitors (olaparib, niraparib, rucaparib)",
            "somatic_disease": "High-grade serous ovarian carcinoma, breast cancer",
        },
        ("EGFR", "c.2573T>G"): {
            "variation_id": "VCV000016609",
            "variant_name": "EGFR c.2573T>G (p.Leu858Arg)",
            "hgvsc": "c.2573T>G",
            "protein_change": "p.Leu858Arg",
            "short_protein": "L858R",
            "alteration_type": "missense",
            "functional_effect": "Gain-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Exon 21 missense constitutively activating EGFR kinase domain",
            "germline_classification": "Likely Benign",
            "germline_disease": "N/A",
            "gnomad_af": None,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved EGFR TKIs (osimertinib preferred per FLAURA)",
            "somatic_disease": "Non-small cell lung cancer",
        },
        ("EGFR", "c.2369C>T"): {
            "variation_id": "VCV000016613",
            "variant_name": "EGFR c.2369C>T (p.Thr790Met)",
            "hgvsc": "c.2369C>T",
            "protein_change": "p.Thr790Met",
            "short_protein": "T790M",
            "alteration_type": "missense",
            "functional_effect": "Gain-of-function (Drug Resistance)",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Exon 20 gatekeeper resistance alteration",
            "germline_classification": "Uncertain Significance",
            "germline_disease": "Hereditary lung cancer susceptibility (rare)",
            "gnomad_af": None,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "Sensitive to osimertinib; confers resistance to gefitinib/erlotinib/afatinib",
            "somatic_disease": "Non-small cell lung cancer",
        },
        ("EGFR", "c.2389T>A"): {
            "variation_id": "CIViC:VID:505",
            "variant_name": "EGFR c.2389T>A (p.Cys797Ser)",
            "hgvsc": "c.2389T>A",
            "protein_change": "p.Cys797Ser",
            "short_protein": "C797S",
            "alteration_type": "missense",
            "functional_effect": "Gain-of-function (Covalent TKI Resistance)",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Abolishes Cys797 covalent binding site of osimertinib",
            "germline_classification": "N/A",
            "germline_disease": "N/A",
            "gnomad_af": None,
            "somatic_tier": "Tier II-C",
            "evidence_level": "B",
            "therapeutic_implications": "Confers resistance to osimertinib",
            "somatic_disease": "Non-small cell lung cancer",
        },
        ("KRAS", "c.35G>A"): {
            "variation_id": "VCV000012582",
            "variant_name": "KRAS c.35G>A (p.Gly12Asp)",
            "hgvsc": "c.35G>A",
            "protein_change": "p.Gly12Asp",
            "short_protein": "G12D",
            "alteration_type": "missense",
            "functional_effect": "Gain-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Codon 12 hotspot mutation trapping GTP-bound active state",
            "germline_classification": "Pathogenic",
            "germline_disease": "RASopathy / Cardiofaciocutaneous syndrome (germline)",
            "gnomad_af": None,
            "somatic_tier": "Tier III (unknown clinical significance)",
            "evidence_level": "D",
            "therapeutic_implications": "Confers resistance to anti-EGFR mAbs (cetuximab/panitumumab) in CRC; no FDA-approved G12D inhibitor",
            "somatic_disease": "Colorectal adenocarcinoma, pancreatic ductal adenocarcinoma, NSCLC",
        },
        ("KRAS", "c.34G>T"): {
            "variation_id": "VCV000012578",
            "variant_name": "KRAS c.34G>T (p.Gly12Cys)",
            "hgvsc": "c.34G>T",
            "protein_change": "p.Gly12Cys",
            "short_protein": "G12C",
            "alteration_type": "missense",
            "functional_effect": "Gain-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Codon 12 cysteine substitution susceptible to covalent GDP-state inhibitors",
            "germline_classification": "Uncertain Significance",
            "germline_disease": "N/A",
            "gnomad_af": None,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved covalent G12C inhibitors (adagrasib, sotorasib; ± cetuximab/panitumumab in CRC)",
            "somatic_disease": "Non-small cell lung cancer, colorectal cancer",
        },
        ("TP53", "c.524G>A"): {
            "variation_id": "VCV000012356",
            "variant_name": "TP53 c.524G>A (p.Arg175His)",
            "hgvsc": "c.524G>A",
            "protein_change": "p.Arg175His",
            "short_protein": "R175H",
            "alteration_type": "missense",
            "functional_effect": "Loss-of-function / Dominant-negative",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Conformational DNA-binding domain hotspot abolishing wild-type transactivation",
            "germline_classification": "Pathogenic",
            "germline_disease": "Li-Fraumeni syndrome (germline only)",
            "gnomad_af": None,
            "somatic_tier": "Tier II-C",
            "evidence_level": "C",
            "therapeutic_implications": "Adverse prognostic marker; evaluate biomarker-matched clinical trials",
            "somatic_disease": "Solid tumors (ovarian, breast, lung, colorectal)",
        },
        ("BRAF", "c.1799T>A"): {
            "variation_id": "VCV000013961",
            "variant_name": "BRAF c.1799T>A (p.Val600Glu)",
            "hgvsc": "c.1799T>A",
            "protein_change": "p.Val600Glu",
            "short_protein": "V600E",
            "alteration_type": "missense",
            "functional_effect": "Gain-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Monomeric Class I constitutive kinase activation in activation segment",
            "germline_classification": "Pathogenic",
            "germline_disease": "Cardiofaciocutaneous syndrome (germline)",
            "gnomad_af": None,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved BRAF + MEK inhibitor combination (dabrafenib + trametinib; encorafenib + cetuximab in CRC)",
            "somatic_disease": "Melanoma, colorectal cancer, NSCLC, anaplastic thyroid cancer",
        },
        ("PIK3CA", "c.3140A>G"): {
            "variation_id": "VCV000017690",
            "variant_name": "PIK3CA c.3140A>G (p.His1047Arg)",
            "hgvsc": "c.3140A>G",
            "protein_change": "p.His1047Arg",
            "short_protein": "H1047R",
            "alteration_type": "missense",
            "functional_effect": "Gain-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Kinase domain hotspot hyperactivating PI3K-AKT-mTOR signaling",
            "germline_classification": "Pathogenic",
            "germline_disease": "PIK3CA-related overgrowth spectrum (PROS)",
            "gnomad_af": None,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved PI3K-alpha/AKT inhibitors (alpelisib, inavolisib, capivasertib + fulvestrant)",
            "somatic_disease": "HR+/HER2- metastatic breast cancer",
        },
        ("ALK", "fusion"): {
            "variation_id": "VCV000030711",
            "variant_name": "EML4-ALK fusion",
            "hgvsc": "fusion",
            "protein_change": "EML4-ALK fusion",
            "short_protein": "fusion",
            "alteration_type": "fusion",
            "functional_effect": "Gain-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Constitutive ALK kinase activation via chromosomal inversion/fusion",
            "germline_classification": "N/A",
            "germline_disease": "N/A",
            "gnomad_af": None,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved ALK TKIs (alectinib, brigatinib, lorlatinib)",
            "somatic_disease": "Non-small cell lung cancer",
        },
        ("MET", "amplification"): {
            "variation_id": "CIViC:MPID:170",
            "variant_name": "MET Amplification",
            "hgvsc": "amplification",
            "protein_change": "amplification",
            "short_protein": "amplification",
            "alteration_type": "copy_number_gain",
            "functional_effect": "Gain-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Focal MET copy-number amplification driving RTK bypass signaling",
            "germline_classification": "N/A",
            "germline_disease": "N/A",
            "gnomad_af": None,
            "somatic_tier": "Tier II-C",
            "evidence_level": "B",
            "therapeutic_implications": "MET TKI investigation (capmatinib, tepotinib, savolitinib)",
            "somatic_disease": "Non-small cell lung cancer",
        },
        ("ERBB2", "amplification"): {
            "variation_id": "CIViC:MPID:33",
            "variant_name": "ERBB2 (HER2) Amplification",
            "hgvsc": "amplification",
            "protein_change": "amplification",
            "short_protein": "amplification",
            "alteration_type": "copy_number_gain",
            "functional_effect": "Gain-of-function",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "HER2 receptor overexpression via focal 17q12 amplification",
            "germline_classification": "N/A",
            "germline_disease": "N/A",
            "gnomad_af": None,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved HER2-directed therapies (trastuzumab, pertuzumab, trastuzumab deruxtecan)",
            "somatic_disease": "Breast cancer, gastric/GEJ adenocarcinoma, colorectal cancer",
        },
        ("IDH1", "c.395G>A"): {
            "variation_id": "VCV000018725",
            "variant_name": "IDH1 c.395G>A (p.Arg132His)",
            "hgvsc": "c.395G>A",
            "protein_change": "p.Arg132His",
            "short_protein": "R132H",
            "alteration_type": "missense",
            "functional_effect": "Neomorphic gain-of-function (2-HG oncometabolite)",
            "somatic_oncogenicity": "Oncogenic",
            "consequence": "Neomorphic production of D-2-hydroxyglutarate",
            "germline_classification": "N/A",
            "germline_disease": "N/A",
            "gnomad_af": None,
            "somatic_tier": "Tier I-A",
            "evidence_level": "A",
            "therapeutic_implications": "FDA-approved IDH inhibitors (ivosidenib, vorasidenib)",
            "somatic_disease": "Cholangiocarcinoma, acute myeloid leukemia, IDH-mutant glioma",
        },
    }

    _COSMIC_DB = {
        "BRCA1": {"cosmic_id": "COSM20001", "mutation_type": "frameshift", "tissue": "ovary", "somatic_frequency": 0.04},
        "EGFR": {"cosmic_id": "COSM6224", "mutation_type": "missense", "tissue": "lung", "somatic_frequency": 0.15},
        "KRAS": {"cosmic_id": "COSM521", "mutation_type": "missense", "tissue": "pancreas", "somatic_frequency": 0.30},
        "TP53": {"cosmic_id": "COSM10648", "mutation_type": "missense", "tissue": "multiple", "somatic_frequency": 0.28},
        "BRAF": {"cosmic_id": "COSM476", "mutation_type": "missense", "tissue": "skin", "somatic_frequency": 0.50},
        "PIK3CA": {"cosmic_id": "COSM775", "mutation_type": "missense", "tissue": "breast", "somatic_frequency": 0.27},
        "ALK": {"cosmic_id": "COSM28055", "mutation_type": "fusion", "tissue": "lung", "somatic_frequency": 0.03},
        "MET": {"cosmic_id": "COSM707", "mutation_type": "copy_number_gain", "tissue": "lung", "somatic_frequency": 0.04},
        "ERBB2": {"cosmic_id": "COSM14060", "mutation_type": "copy_number_gain", "tissue": "breast", "somatic_frequency": 0.15},
        "IDH1": {"cosmic_id": "COSM28746", "mutation_type": "missense", "tissue": "cns", "somatic_frequency": 0.12},
    }

    @classmethod
    def _lookup_record(cls, gene: str, alteration: str) -> Optional[Dict[str, Any]]:
        g = str(gene or "").strip().upper()
        alt = str(alteration or "").strip()
        if not g or not alt or alt == "c.unknown":
            return None

        # 1. Exact (gene, hgvsc) lookup
        if (g, alt) in cls._CLINVAR_DB:
            return cls._CLINVAR_DB[(g, alt)]

        # 2. Match by normalized short protein change, HGVS protein, fusion, or amplification
        alt_short = short_protein_change(alt) or alt
        alt_low = alt.lower()
        for (rec_gene, _), rec in cls._CLINVAR_DB.items():
            if rec_gene != g:
                continue
            if alt_low in (
                rec["hgvsc"].lower(),
                rec["protein_change"].lower(),
                rec.get("short_protein", "").lower(),
            ):
                return rec
            if alt_short.upper() == rec.get("short_protein", "").upper():
                return rec
            if "fusion" in alt_low and rec.get("alteration_type") == "fusion":
                return rec
            if ("amp" in alt_low or "copy gain" in alt_low) and rec.get("alteration_type") == "copy_number_gain":
                return rec
        return None

    @staticmethod
    def annotate_variant(gene: str, hgvsc: str) -> dict:
        """
        Annotates a specific variant by gene and coding/protein/structural alteration.
        Preserves distinct `germline_assessment`, `somatic_oncogenicity`, and `somatic_actionability`.
        """
        raw_gene = str(gene or "").strip()
        raw_alt = str(hgvsc or "").strip()
        if " " in raw_gene and (not raw_alt or raw_alt == "c.unknown"):
            parts = raw_gene.split(None, 1)
            norm_gene = parts[0].upper()
            effective_alt = parts[1].strip()
        else:
            norm_gene = raw_gene.upper()
            effective_alt = raw_alt

        record = VariantAnnotator._lookup_record(norm_gene, effective_alt)
        cosmic_data = VariantAnnotator._COSMIC_DB.get(norm_gene, {})
        oncokb_roles = _load_oncokb_gene_roles()
        gene_role = oncokb_roles.get(norm_gene)

        if record:
            germline = {
                "classification": record["germline_classification"],
                "disease": record["germline_disease"],
                "gnomad_af": record["gnomad_af"],
            }
            somatic = {
                "oncogenicity": record["somatic_oncogenicity"],
                "functional_effect": record["functional_effect"],
                "tier": record["somatic_tier"],
                "evidence_level": record["evidence_level"],
                "therapeutic_implications": record["therapeutic_implications"],
                "disease": record["somatic_disease"],
            }
            variant_name = record["variant_name"]
            consequence = record["consequence"]
            clinical_sig = record["germline_classification"]
            disease_assoc = record["somatic_disease"]
            evidence_level = record["evidence_level"]
            resolved_hgvsc = raw_alt if raw_alt == "c.unknown" else record["hgvsc"]
            sources = ["ClinVar", "CIViC", "COSMIC"] + (["OncoKB-CancerGeneList"] if gene_role else [])
        else:
            is_truncating_tsg = (
                gene_role in ("TSG", "ONCOGENE_AND_TSG")
                and any(tok in effective_alt.lower() for tok in ("fs", "*", "ter", "del", "splice"))
                and effective_alt != "c.unknown"
            )
            germline = {
                "classification": "Likely Pathogenic" if is_truncating_tsg else "VUS",
                "disease": "unknown",
                "gnomad_af": None,
            }
            somatic = {
                "oncogenicity": "Likely Oncogenic" if is_truncating_tsg else "Unknown Oncogenic Effect",
                "functional_effect": "Predicted Loss-of-function" if is_truncating_tsg else "Uncharacterized",
                "tier": "Tier II-C" if is_truncating_tsg else "Tier III (unknown clinical significance)",
                "evidence_level": "C" if is_truncating_tsg else "D",
                "therapeutic_implications": "Evaluate tumour-type specific clinical trials; no variant-specific FDA approval in local reference",
                "disease": "Solid tumor",
            }
            variant_name = f"{norm_gene} {raw_alt}"
            consequence = "Truncating tumor-suppressor alteration" if is_truncating_tsg else "Unknown coding alteration"
            clinical_sig = germline["classification"]
            disease_assoc = "unknown"
            evidence_level = somatic["evidence_level"]
            resolved_hgvsc = raw_alt
            sources = ["OncoKB-CancerGeneList"] if gene_role else ["Unknown"]

        return {
            "gene": norm_gene,
            "gene_role": gene_role,
            "hgvsc": resolved_hgvsc,
            "variant_name": variant_name,
            "consequence": consequence,
            "clinical_significance": clinical_sig,
            "somatic_oncogenicity": somatic["oncogenicity"],
            "functional_effect": somatic["functional_effect"],
            "disease_association": disease_assoc,
            "evidence_level": evidence_level,
            "actionability_tier": somatic["tier"],
            "germline_assessment": germline,
            "somatic_actionability": somatic,
            "cosmic_id": cosmic_data.get("cosmic_id", "unknown"),
            "somatic_frequency": cosmic_data.get("somatic_frequency", 0.0),
            "sources": sources,
        }

    @staticmethod
    def annotate_panel(variant_list: list) -> list:
        annotated = []
        for item in variant_list:
            if isinstance(item, dict):
                g = item.get("gene", "")
                h = item.get("hgvsc") or item.get("variant") or "c.unknown"
                annotated.append(VariantAnnotator.annotate_variant(g, h))
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                annotated.append(VariantAnnotator.annotate_variant(item[0], item[1]))
            else:
                raise ValueError("Items in variant_list must be dicts with 'gene' and 'hgvsc' or (gene, hgvsc) tuples")
        return annotated

    @staticmethod
    def classify_pathogenicity(variant: dict) -> str:
        germline = variant.get("germline_assessment", {})
        sig = germline.get("classification") or variant.get("clinical_significance", "VUS")
        valid_classes = {"Pathogenic", "Likely Pathogenic", "VUS", "Likely Benign", "Benign"}
        return sig if sig in valid_classes else "VUS"
