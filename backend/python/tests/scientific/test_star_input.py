"""
backend/python/tests/scientific/test_star_input.py

STAR TPM input: genes are matched the way training matched them, values on another scale are refused, and the
models built on RSEM values do not run on it.
"""

from unittest import mock

import numpy as np
import pytest

from backend.python.compute.tumor_intelligence import cancer_registry, star_input
from backend.python.compute.tumor_intelligence.cancer_registry import CancerSpecialistRegistry

KEYS = {"TP53": ["TP53", "ENSG00000141510.18", "ENSG00000141510"], "A2BP1": ["A2BP1", "ENSG00000078328.21", "ENSG00000078328", "RBFOX1"]}


@pytest.fixture
def keys():
    with mock.patch.object(star_input, "_accepted_keys", return_value=KEYS):
        yield


def test_ensembl_ids_with_or_without_version_and_current_symbols_are_matched(keys):
    found = star_input.to_model_genes({"ENSG00000141510.18": 5.0, "RBFOX1": 2.0}, ["TP53", "A2BP1"])
    assert found == {"TP53": 5.0, "A2BP1": 2.0}
    assert star_input.to_model_genes({"ENSG00000141510": 4.0}, ["TP53"]) == {"TP53": 4.0}


def test_a_gene_given_twice_keeps_the_higher_value(keys):
    assert star_input.to_model_genes({"ENSG00000078328": 1.0, "RBFOX1": 3.0}, ["A2BP1"]) == {"A2BP1": 3.0}


@pytest.mark.parametrize("value", [-1.0, 300.0, float("nan")])
def test_values_off_the_log_scale_are_refused(keys, value):
    with pytest.raises(ValueError):
        star_input.to_model_genes({"TP53": value}, ["TP53"])


def test_missing_genes_are_nan_and_lower_the_coverage():
    artifact = {"genes": ["G1", "G2", "G3", "G4"], "classes": ["A", "B"]}
    seen = {}

    def fake(_, row):
        seen["row"] = row
        return np.array([[0.25, 0.75]])

    with mock.patch("backend.python.compute.tumor_intelligence.cancer_typer.typer_probabilities", fake):
        probabilities, coverage = star_input.type_probabilities_star(artifact, {"G1": 1.0, "G3": 2.0, "G4": 0.0})
    assert probabilities == {"A": 0.25, "B": 0.75}
    assert coverage == 0.75
    assert np.isnan(seen["row"][0, 1])


RESULTS = {
    "groups": {"GDC STAR, primary": {"new_mean_cancer_recall": 0.813}},
    "per_cancer": {
        "LUAD": {"samples": 51, "cohorts": ["CDDP_EAGLE-1"], "new": 0.90, "confused": "ESCA (4)"},
        "OV": {"samples": 66, "cohorts": ["PCAWG OV-AU"], "new": 0.015, "confused": "CESC (54)"},
    },
}


@pytest.mark.parametrize("code, status, warned", [("LUAD", "tested", False), ("OV", "weak", True), ("ACC", "not_tested", False)])
def test_each_cancer_shows_what_the_type_test_found(code, status, warned):
    with mock.patch.object(star_input, "_typer_results", return_value=RESULTS):
        result = star_input.typer_validation(code)
    assert result["status"] == status
    assert ("warning" in result) == warned
    assert "81.3%" in result["summary"]


def test_an_unknown_format_is_refused_before_anything_runs():
    with pytest.raises(ValueError, match="expressionFormat"):
        CancerSpecialistRegistry.score({"cancerType": "LUAD", "expression": {"TP53": 1.0}, "expressionFormat": "fpkm"})


@pytest.fixture
def star(keys):
    typer = {"genes": ["TP53", "A2BP1"], "classes": ["BRCA", "LUAD"]}
    specialist = {"outcome": {"status": "trained", "adds_to_clinical": False,
                              "model": {"clinical_columns": ["age"], "gene_weights": np.ones(2)}}}
    with mock.patch.object(CancerSpecialistRegistry, "_ready", return_value=True), \
         mock.patch.object(cancer_registry, "load_typer", return_value=typer), \
         mock.patch.object(cancer_registry, "_load_specialist", return_value=specialist), \
         mock.patch.object(cancer_registry, "external_status", return_value={"tested": False}), \
         mock.patch.object(cancer_registry, "typer_validation", return_value={"status": "tested", "summary": "x"}), \
         mock.patch.object(cancer_registry, "familiarity", return_value={"status": "familiar"}), \
         mock.patch.object(CancerSpecialistRegistry, "_tissue_call_v2", return_value=None) as tissue:
        yield tissue


def _score(probabilities, coverage=1.0, code="LUAD"):
    with mock.patch.object(cancer_registry, "type_probabilities_star", return_value=(probabilities, coverage)):
        return CancerSpecialistRegistry.score({"cancerType": code, "expression": {"TP53": 1.0, "A2BP1": 2.0}, "expressionFormat": "star_tpm"})


def test_star_input_with_too_few_genes_is_refused(star):
    with pytest.raises(ValueError, match="at least 90%"):
        _score({"BRCA": 0.1, "LUAD": 0.9}, coverage=0.5)


def test_star_input_that_does_not_look_like_the_declared_cancer_gets_no_result(star):
    result = _score({"BRCA": 0.99, "LUAD": 0.01})
    assert result["status"] == "out_of_scope"
    assert result["typeCheck"]["model"] == "newer type model"


def test_star_input_does_not_run_models_built_on_rsem(star):
    result = _score({"BRCA": 0.1, "LUAD": 0.9})
    assert result["status"] == "success"
    assert result["familiarity"]["status"] == "familiar"
    assert result["tumorVsNormal"]["status"] == "refused" and "RSEM" in result["tumorVsNormal"]["reason"]
    assert result["outcomeRisk"]["status"] == "refused" and "RSEM" in result["outcomeRisk"]["reason"]
    assert result["inputNotice"] == star_input.STAR_INPUT_NOTICE
    star.assert_called_once()


def test_an_unfamiliar_star_sample_gets_no_result(star):
    with mock.patch.object(cancer_registry, "familiarity", return_value={"status": "unfamiliar", "evidence": "Wrong 35% above the limit."}):
        result = _score({"BRCA": 0.1, "LUAD": 0.9})
    assert result["status"] == "out_of_scope" and "unlike the tumors" in result["reason"]


def test_colon_and_rectal_cancer_are_scored_together():
    probabilities = {"COAD": 0.03, "READ": 0.04, "LUAD": 0.93}
    assert star_input.declared_probability(probabilities, "COAD") == pytest.approx(0.07)
    assert star_input.declared_probability(probabilities, "LUAD") == 0.93


def test_familiarity_compares_with_the_measured_limit():
    class Genome:
        def residual(self, row):
            return np.array([0.9])

    artifact = {"genes": ["G1"], "columns": [0], "genome": Genome()}
    metrics = {"familiarity_limit": 0.7, "error_when_unfamiliar": 0.35, "error_when_familiar": 0.09}
    with mock.patch.object(star_input, "gate_metrics", return_value=metrics):
        result = star_input.familiarity(artifact, {"G1": 1.0})
    assert result["status"] == "unfamiliar" and "35%" in result["evidence"]


def test_a_cancer_the_gate_often_refuses_carries_a_warning():
    gate = {"per_cancer": {"HNSC": {"gate_refused": 0.31}}}
    with mock.patch.object(star_input, "_typer_results", return_value=RESULTS), mock.patch.object(star_input, "gate_metrics", return_value=gate):
        result = star_input.typer_validation("HNSC")
    assert "31%" in result["gateWarning"]


METRICS = {"tumor_only": {"BRCA (CMI-MBC)": {"new": {"tumors_called_normal": 0.397}}}}


@pytest.mark.parametrize("clinical, payload, refused", [
    ({"stage": 4}, {}, True),
    ({"stage": 2}, {"sampleType": "metastasis"}, True),
    ({"stage": 2}, {}, False),
    ({}, {}, False),
])
def test_metastatic_breast_samples_get_no_tissue_call(clinical, payload, refused):
    with mock.patch.object(cancer_registry, "_tissue_test_metrics", return_value=METRICS):
        result = cancer_registry.metastatic_refusal("BRCA", clinical, payload)
    assert (result is not None) == refused
    if refused:
        assert "39.7%" in result["reason"]


def test_other_cancers_keep_their_tissue_call_when_metastatic():
    with mock.patch.object(cancer_registry, "_tissue_test_metrics", return_value=METRICS):
        assert cancer_registry.metastatic_refusal("LUAD", {"stage": 4}, {}) is None
