from scipy.stats import hypergeom

# Approximate count of human protein-coding genes, the background for the hypergeometric test.
BACKGROUND_GENES = 20000

class PathwayEnrichmentEngine:
    """
    Computes pathway enrichment scores and hierarchy for a set of input genes.
    Useful for identifying key oncogenic signaling pathways disrupted in a tumor.
    """

    _PATHWAY_DB = [
        {"pathway_id": "R-HSA-5685939", "name": "Homologous Recombination", "genes": ["BRCA1", "BRCA2", "RAD51", "PALB2", "ATM", "CHEK2", "NBN"]},
        {"pathway_id": "R-HSA-177929", "name": "EGFR Kinase Signaling", "genes": ["EGFR", "GRB2", "SOS1", "GAB1", "ERBB2", "ERBB3"]},
        {"pathway_id": "R-HSA-5673001", "name": "RAS-MAPK Cascade", "genes": ["KRAS", "HRAS", "NRAS", "BRAF", "RAF1", "MAP2K1", "MAPK1"]},
        {"pathway_id": "R-HSA-2219528", "name": "PI3K-AKT Signaling", "genes": ["PIK3CA", "PIK3CB", "AKT1", "PTEN", "MTOR", "TSC1", "TSC2"]},
        {"pathway_id": "R-HSA-3700989", "name": "TP53 Regulation of Cell Death", "genes": ["TP53", "MDM2", "BAX", "BCL2", "CDKN1A", "CASP3"]},
        {"pathway_id": "R-HSA-9006931", "name": "ALK Signaling", "genes": ["ALK", "NPM1", "EML4", "STAT3", "JAK2"]},
        {"pathway_id": "R-HSA-1640170", "name": "DNA Mismatch Repair", "genes": ["MLH1", "MSH2", "MSH6", "PMS2", "EPCAM"]}
    ]

    @staticmethod
    def enrich_variants(variant_genes):
        """
        Calculates pathway enrichment for a list of variant genes.
        
        Args:
            variant_genes (list): List of gene strings.
            
        Returns:
            dict: Contains 'enriched_pathways' sorted by p_value ascending.
        """
        enriched_pathways = []
        variant_set = set(variant_genes)
        
        for pathway in PathwayEnrichmentEngine._PATHWAY_DB:
            pathway_genes = set(pathway["genes"])
            matched_genes = list(variant_set.intersection(pathway_genes))
            genes_hit = len(matched_genes)
            total_genes = len(pathway_genes)
            
            if genes_hit > 0:
                p_value = float(hypergeom.sf(genes_hit - 1, BACKGROUND_GENES, total_genes, len(variant_set)))
                fold_enrichment = (genes_hit / len(variant_set)) / (total_genes / BACKGROUND_GENES)
                
                enriched_pathways.append({
                    "pathway_id": pathway["pathway_id"],
                    "pathway_name": pathway["name"],
                    "p_value": p_value,
                    "genes_hit": genes_hit,
                    "total_genes": total_genes,
                    "fold_enrichment": fold_enrichment,
                    "matched_genes": matched_genes
                })
                
        enriched_pathways.sort(key=lambda x: x["p_value"])
        return {"enriched_pathways": enriched_pathways}

    @staticmethod
    def compute_pathway_impact_score(enriched_pathways):
        """
        Share of the listed pathways enriched after Bonferroni correction.
        
        Args:
            enriched_pathways (list): Output from enrich_variants.
            
        Returns:
            float: Score between 0.0 and 1.0.
        """
        if not enriched_pathways:
            return 0.0
            
        significant = sum(p["p_value"] * len(PathwayEnrichmentEngine._PATHWAY_DB) < 0.05 for p in enriched_pathways)
        return significant / len(PathwayEnrichmentEngine._PATHWAY_DB)
