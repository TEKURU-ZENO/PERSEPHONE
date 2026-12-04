import time
from backend.python.compute.genomics.variant_annotator import VariantAnnotator
from backend.python.compute.genomics.pathway_enrichment import PathwayEnrichmentEngine
from backend.python.compute.genomics.biomarker_scorer import BiomarkerScorer
from backend.python.compute.genomics.signature_classifier import MutationSignatureClassifier


class GenomicsRegistry:
    """
    Orchestrates the genomic intelligence pipeline for PERSEPHONE.
    Processes somatic/germline variants, CNVs, fusions, pathway enrichment,
    AMP/ASCO/CAP actionability scoring, and COSMIC v3.4 signature deconvolution.
    Never invents TMB, MSI, or mutational signatures when unmeasured.
    """

    @staticmethod
    def run_genomic_pipeline(patient_variants):
        start_time = time.time()

        raw_genes_input = patient_variants.get("genes", [])
        variant_count = patient_variants.get("variant_count")
        exome_size_mb = float(patient_variants.get("exome_size_mb") or 30.0)
        msi_loci = patient_variants.get("microsatellite_loci")
        tumor_purity = patient_variants.get("tumor_purity")

        raw_variants = patient_variants.get("variants")
        gene_symbols = []
        if not raw_variants:
            raw_variants = []
            for g in raw_genes_input:
                if isinstance(g, dict):
                    raw_variants.append(g)
                    if g.get("gene"):
                        gene_symbols.append(str(g["gene"]).split()[0].upper())
                elif isinstance(g, (list, tuple)) and len(g) == 2:
                    raw_variants.append({"gene": g[0], "hgvsc": g[1]})
                    gene_symbols.append(str(g[0]).upper())
                else:
                    text = str(g).strip()
                    if " " in text:
                        sym, alt = text.split(None, 1)
                        raw_variants.append({"gene": sym, "hgvsc": alt.strip()})
                        gene_symbols.append(sym.upper())
                    else:
                        raw_variants.append({"gene": text, "hgvsc": "c.unknown"})
                        if text:
                            gene_symbols.append(text.upper())
        else:
            for item in raw_variants:
                if isinstance(item, dict) and item.get("gene"):
                    gene_symbols.append(str(item["gene"]).upper())
                elif isinstance(item, (list, tuple)) and len(item) >= 1:
                    gene_symbols.append(str(item[0]).upper())

        annotated_variants = VariantAnnotator.annotate_panel(raw_variants)
        pathway_enrichment = PathwayEnrichmentEngine.enrich_variants(gene_symbols)
        pathway_impact = PathwayEnrichmentEngine.compute_pathway_impact_score(
            pathway_enrichment.get("enriched_pathways", [])
        )
        ranked_biomarkers = BiomarkerScorer.rank_biomarkers(annotated_variants)

        counts_96 = patient_variants.get("counts_96") or patient_variants.get("trinucleotide_counts")
        mutation_signature = MutationSignatureClassifier.classify_signature(counts_96) if counts_96 is not None else None
        tmb = MutationSignatureClassifier.compute_tmb(variant_count, exome_size_mb=exome_size_mb) if variant_count is not None else None
        msi = MutationSignatureClassifier.compute_msi_score(msi_loci) if msi_loci else None

        quality_warnings = []
        if tumor_purity is not None and float(tumor_purity) < 0.20:
            quality_warnings.append(f"Low tumour purity ({float(tumor_purity):.0%} < 20%): interpret copy-number losses cautiously.")

        processing_time_ms = int((time.time() - start_time) * 1000)

        return {
            "annotated_variants": annotated_variants,
            "pathway_enrichment": pathway_enrichment,
            "ranked_biomarkers": ranked_biomarkers,
            "mutation_signature": mutation_signature,
            "tmb": tmb,
            "msi": msi,
            "tumor_purity": float(tumor_purity) if tumor_purity is not None else None,
            "quality_warnings": quality_warnings,
            "pathway_impact_score": pathway_impact,
            "processing_time_ms": processing_time_ms,
        }
