"""
PERSEPHONE Biomarker Actionability Scorer (AMP/ASCO/CAP Somatic Standards).

Crucially evaluates somatic clinical actionability from `somatic_actionability`
and `somatic_oncogenicity` first—never misclassifying somatic activating drivers
(such as `EGFR L858R` or `KRAS G12C`) as Benign/Tier IV due to ClinVar germline fields.
"""


class BiomarkerScorer:
    """
    Scores and ranks genomic biomarkers according to AMP/ASCO/CAP somatic tiers.
    """

    @staticmethod
    def score_actionability(annotated_variant: dict) -> dict:
        gene = annotated_variant.get("gene", "")
        somatic = annotated_variant.get("somatic_actionability") or {}
        somatic_tier = somatic.get("tier") or annotated_variant.get("actionability_tier")
        somatic_onco = annotated_variant.get("somatic_oncogenicity") or somatic.get("oncogenicity", "")
        clinical_sig = annotated_variant.get("clinical_significance", "VUS")
        evidence_level = somatic.get("evidence_level") or annotated_variant.get("evidence_level", "D")

        if somatic_tier and somatic_tier.startswith(("Tier I-", "Tier II-")):
            tier = somatic_tier.split(" (")[0]
        elif somatic_onco in ("Oncogenic", "Likely Oncogenic") or clinical_sig == "Pathogenic":
            if evidence_level == "A":
                tier = "Tier I-A"
            elif evidence_level == "B":
                tier = "Tier I-B"
            elif evidence_level == "C":
                tier = "Tier II-C"
            else:
                tier = "Tier III"
        elif clinical_sig in ("Benign", "Likely Benign") and somatic_onco not in ("Oncogenic", "Likely Oncogenic"):
            tier = "Tier IV"
        else:
            tier = "Tier III"

        if somatic.get("therapeutic_implications") and "No approved targeted therapy in local" not in somatic.get("therapeutic_implications", ""):
            therapeutic_implications = somatic["therapeutic_implications"]
        else:
            variant_desc = (
                str(annotated_variant.get("variant", ""))
                + " "
                + str(annotated_variant.get("variant_name", ""))
                + " "
                + str(annotated_variant.get("hgvsc", ""))
            ).upper()
            if gene == "KRAS":
                if "G12C" in variant_desc or "C.34G>T" in variant_desc:
                    therapeutic_implications = "KRAS G12C inhibitor candidate (adagrasib/sotorasib)"
                elif "G12D" in variant_desc or "C.35G>A" in variant_desc:
                    therapeutic_implications = "No approved targeted therapy; anti-EGFR mAb resistance in CRC; clinical trial candidate"
                else:
                    therapeutic_implications = "RAS pathway alteration; evaluate trial eligibility or standard therapy"
            else:
                therapies = {
                    "BRCA1": "PARP inhibitor candidate (olaparib/niraparib/rucaparib)",
                    "BRCA2": "PARP inhibitor candidate (olaparib/niraparib/rucaparib/talazoparib)",
                    "EGFR": "EGFR TKI candidate (osimertinib)",
                    "MET": "MET TKI candidate (capmatinib/tepotinib/savolitinib)",
                    "TP53": "Monitor; evaluate biomarker-matched trials",
                    "BRAF": "BRAF + MEK inhibitor candidate (dabrafenib + trametinib)",
                    "PIK3CA": "PI3K/AKT pathway inhibitor candidate (alpelisib/capivasertib)",
                    "ALK": "ALK TKI candidate (alectinib/brigatinib/lorlatinib)",
                    "ERBB2": "HER2-targeted therapy candidate (trastuzumab/trastuzumab deruxtecan)",
                    "IDH1": "IDH1 inhibitor candidate (ivosidenib/vorasidenib)",
                }
                therapeutic_implications = therapies.get(gene, "No specific targeted therapy indicated")

        return {
            "actionability_tier": tier,
            "evidence_level": evidence_level,
            "therapeutic_implications": therapeutic_implications,
        }

    @staticmethod
    def rank_biomarkers(annotated_variants: list) -> list:
        tier_values = {
            "Tier I-A": 1,
            "Tier I-B": 2,
            "Tier II-C": 3,
            "Tier II-D": 4,
            "Tier III": 5,
            "Tier IV": 6,
        }
        scored = []
        for variant in annotated_variants:
            actionability = BiomarkerScorer.score_actionability(variant)
            scored.append({**variant, **actionability})

        scored.sort(key=lambda x: tier_values.get(x["actionability_tier"], 99))
        for idx, variant in enumerate(scored):
            variant["rank"] = idx + 1
        return scored

    @staticmethod
    def classify_evidence_tier(variant: dict, indication=None) -> str:
        somatic = variant.get("somatic_actionability") or {}
        if somatic.get("evidence_level") in ("A", "B", "C", "D"):
            return somatic["evidence_level"]
        sig = variant.get("clinical_significance", "VUS")
        freq = variant.get("somatic_frequency", 0.0)
        if sig == "Pathogenic" and freq > 0.1:
            return "A"
        if sig == "Pathogenic":
            return "B"
        if sig == "Likely Pathogenic":
            return "C"
        return "D"
