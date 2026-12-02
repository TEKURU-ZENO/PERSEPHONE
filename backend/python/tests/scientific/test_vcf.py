"""Annotated VCF ingestion: gene-level findings from VEP or SnpEff annotations, and every unused line reported."""
import pytest

from backend.python.compute.genomics.vcf import parse_vcf, short_protein_change

HEADER = "##fileformat=VCFv4.2\n"
VEP = HEADER + '##INFO=<ID=CSQ,Number=.,Type=String,Description="Consequence annotations from Ensembl VEP. Format: Allele|Consequence|IMPACT|SYMBOL|Gene|HGVSc|HGVSp">\n'
COLS = "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tTUMOR\n"


def test_short_protein_change():
    assert short_protein_change("ENSP000:p.Leu858Arg") == "L858R"
    assert short_protein_change("p.Glu746_Ala750del") == "E746_A750del"
    assert short_protein_change("p.Arg273Ter") == "R273*"
    assert short_protein_change("p.(Gly12Asp)") == "G12D"
    assert short_protein_change("p.Leu858=") is None
    assert short_protein_change("") is None


def test_vep_annotated_file():
    vcf = VEP + COLS + "\n".join([
        "7\t55259515\t.\tT\tG\t.\tPASS\tCSQ=G|missense_variant|MODERATE|EGFR|ENSG1|ENST1:c.2573T>G|ENSP1:p.Leu858Arg\tGT:AD\t0/1:60,40",
        "17\t7577120\t.\tC\tT\t.\tPASS\tCSQ=T|synonymous_variant|LOW|TP53|ENSG2|ENST2:c.1C>T|ENSP2:p.Leu1=\tGT:AF\t0/1:0.3",
        "12\t25398284\t.\tC\tT\t.\tLowQual\tCSQ=T|missense_variant|MODERATE|KRAS|ENSG3|ENST3:c.35G>A|ENSP3:p.Gly12Asp\tGT:AF\t0/1:0.2",
        "13\t32900000\t.\tA\tG\t.\tPASS\tCSQ=G|splice_donor_variant|HIGH|BRCA2|ENSG4|ENST4:c.68-2A>G|\tGT:AF\t0/1:0.5",
    ])
    out = parse_vcf(vcf)
    assert out["variants"] == ["EGFR L858R", "BRCA2 c.68-2A>G"]
    assert out["findings"][0]["allele_fraction"] == 0.4
    reasons = " ".join(s["reason"] for s in out["skipped"])
    assert "no protein change" in reasons and "did not pass filters (LowQual)" in reasons


def test_snpeff_annotated_file_and_multiple_alleles():
    vcf = HEADER + COLS + (
        "12\t25398284\t.\tC\tT,A\t.\tPASS\t"
        "ANN=T|missense_variant|MODERATE|KRAS|ENSG|transcript|ENST|protein_coding|2/5|c.35G>A|p.Gly12Asp|,"
        "A|missense_variant|MODERATE|KRAS|ENSG|transcript|ENST|protein_coding|2/5|c.35G>T|p.Gly12Val|;AF=0.1,0.05\t.\t."
    )
    out = parse_vcf(vcf)
    assert out["variants"] == ["KRAS G12D", "KRAS G12V"]
    assert [f["allele_fraction"] for f in out["findings"]] == [0.1, 0.05]


def test_unannotated_lines_are_reported_not_guessed():
    out = parse_vcf(HEADER + COLS + "7\t55259515\t.\tT\tG\t.\tPASS\tDP=100\tGT\t0/1")
    assert out["variants"] == []
    assert "annotate the VCF with VEP or SnpEff" in out["skipped"][0]["reason"]


def test_not_a_vcf():
    with pytest.raises(ValueError):
        parse_vcf("hello")
    with pytest.raises(ValueError):
        parse_vcf("")
