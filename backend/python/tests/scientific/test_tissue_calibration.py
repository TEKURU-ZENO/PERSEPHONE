"""
backend/python/tests/scientific/test_tissue_calibration.py

Checks tumor vs normal thresholds and splits without any data on disk: indeterminate calls never count as
correct, calibration and scoring patients never overlap, and the test cannot run by accident.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts"))

import validate_tissue_models as validator
from backend.python.compute.tumor_intelligence import tissue_calibration as tissue


def test_thresholds_follow_the_rate():
    y = np.array([1] * 100 + [0] * 100)
    p = np.concatenate([np.linspace(0.51, 1.0, 100), np.linspace(0.0, 0.49, 100)])
    strict = tissue.thresholds_at(y, p, 0.99)
    loose = tissue.thresholds_at(y, p, 0.90)
    assert strict["benign_below"] <= loose["benign_below"]
    assert strict["malignant_above"] >= loose["malignant_above"]


def test_overlapping_scores_collapse_to_one_cut():
    y = np.array([1, 1, 0, 0])
    limits = tissue.thresholds_at(y, np.array([0.9, 0.95, 0.1, 0.2]), 0.90)
    assert limits["benign_below"] == limits["malignant_above"]


def test_indeterminate_is_not_a_correct_call():
    y = np.array([1, 1, 0, 0])
    p = np.array([0.9, 0.5, 0.1, 0.5])
    rates = tissue.balanced_call_rate(y, p, {"benign_below": 0.3, "malignant_above": 0.7})
    assert rates == {"tumors_called_tumor": 0.5, "normals_called_normal": 0.5, "balanced": 0.5}


def test_calibration_split_is_stable_and_never_both():
    patients = [f"C3L-{i:05d}" for i in range(2000)]
    calibration = [tissue.is_calibration_patient(p) for p in patients]
    assert calibration == [tissue.is_calibration_patient(p) for p in patients]
    assert 0.4 < np.mean(calibration) < 0.6


def test_selection_holdout_is_about_a_fifth():
    assert 0.15 < np.mean([tissue.is_selection_holdout(f"TCGA-{i:04d}") for i in range(2000)]) < 0.25


def test_features_rank_ignores_scale():
    values = np.array([[1.0, 4.0, 2.0]], dtype=np.float32)
    assert np.array_equal(tissue.features_for(values * 5 + 2, tissue.RANK), tissue.features_for(values, tissue.RANK))
    assert np.array_equal(tissue.features_for(values, tissue.LOG), values)


def test_only_cancers_with_enough_normals_get_a_model():
    labels = np.array(["KIRC"] * 12 + ["ACC"] * 12)
    cohorts = np.array([tissue.TCGA] * 24)
    tissues = np.array([tissue.NORMAL] * 10 + [tissue.TUMOR] * 2 + [tissue.NORMAL] * 9 + [tissue.TUMOR] * 3)
    assert tissue.eligible_cancers(labels, cohorts, tissues) == ["KIRC"]


def test_summary_applies_all_three_criteria():
    y = np.array([1] * 10 + [0] * 10)
    good = validator.summary(y, y.astype(float), np.array(["MALIGNANT"] * 10 + ["BENIGN"] * 10))
    assert good["meets_criteria"] and good["balanced"] == 1.0
    undecided = validator.summary(y, y.astype(float), np.array(["INDETERMINATE"] * 10 + ["BENIGN"] * 10))
    assert undecided["auroc"] == 1.0 and not undecided["meets_criteria"]


def test_paired_difference_finds_a_real_gain():
    y = np.array([1] * 50 + [0] * 50)
    result = validator.paired_difference([(y, np.ones(100), np.zeros(100))], 42)
    assert result == {"estimate": 1.0, "low": 1.0, "high": 1.0}


def test_test_refuses_to_run_without_a_lock(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(validator, "TISSUE_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["validate_tissue_models.py"])
    assert validator.main() == 2
    assert "not locked" in capsys.readouterr().out


def test_normal_samples_are_only_kept_when_asked():
    import validate_cancer_typer as typing_test
    assert typing_test.sample_kind("Normal - solid tissue") is None
    assert typing_test.sample_kind("Normal - solid tissue", include_normals=True) == "normal"
    assert typing_test.sample_kind("Normal - tissue adjacent to primary", include_normals=True) == "normal"
    assert typing_test.sample_kind("Normal - blood derived", include_normals=True) is None
    assert typing_test.sample_kind("Primary tumour - solid tissue", include_normals=True) == "primary"


METRICS = {
    "fresh": {"KIRC (PCAWG RECA-EU)": {"new": {"meets_criteria": True}}},
    "held_out": {"KIRC": {"new": {"meets_criteria": True}}, "UCEC": {"new": {"meets_criteria": False, "tumors_called_tumor": 0.951, "normals_called_normal": 0.889}}},
    "tumor_only": {
        "BRCA (CMI-MBC)": {"new": {"tumors_called_tumor": 0.603, "tumors_called_normal": 0.397}},
        "PRAD (CMI-MPC)": {"new": {"tumors_called_tumor": 0.947, "tumors_called_normal": 0.053}},
    },
}


def test_validation_status_names_what_each_cancer_showed():
    assert tissue.validation_status("KIRC", METRICS)["status"] == "met_criteria"
    assert "warning" not in tissue.validation_status("KIRC", METRICS)
    assert tissue.validation_status("UCEC", METRICS)["status"] == "below_criteria"
    assert tissue.validation_status("PRAD", METRICS)["status"] == "tumors_only"
    assert tissue.validation_status("COAD", METRICS)["status"] == "not_tested"
    assert tissue.validation_status("COAD", None)["status"] == "not_tested"
    assert "warning" in tissue.validation_status("COAD", METRICS)


def test_breast_is_marked_not_validated_with_its_miss_rate():
    status = tissue.validation_status("BRCA", METRICS)
    assert status["status"] == "not_validated"
    assert "39.7%" in status["warning"]
    assert "not reassurance" in status["warning"]


def fitted_artifact():
    """A small fictional model with tumors high in the first genes."""
    generator = np.random.default_rng(0)
    genes = [f"G{i}" for i in range(40)]
    X = generator.normal(5, 1, (60, 40)).astype(np.float32)
    y = np.array([1] * 30 + [0] * 30)
    X[:30, :10] += 6
    ranks = tissue.features_for(X, tissue.RANK)
    genome, model = tissue._fit_tissue_model(ranks, y, np.arange(40), 5, 42)
    entry = {"genome": genome, "model": model, "thresholds": {"benign_below": 0.3, "malignant_above": 0.7}, "threshold_source": "test"}
    return {"genes": genes, "transform": tissue.RANK, "rate": 0.9, "models": {"KIRC": entry}}, X, genes


def test_single_sample_scoring_matches_batch_scoring():
    artifact, X, genes = fitted_artifact()
    batch_p, batch_calls = tissue.score_samples(artifact, "KIRC", X[:4])
    for index in range(4):
        p, call, coverage = tissue.score_expression(artifact, "KIRC", dict(zip(genes, map(float, X[index]))))
        assert abs(p - float(batch_p[index])) < 1e-5
        assert call == batch_calls[index]
        assert coverage == 1.0


def test_missing_genes_are_counted_and_do_not_crash():
    artifact, X, genes = fitted_artifact()
    p, call, coverage = tissue.score_expression(artifact, "KIRC", dict(zip(genes[:20], map(float, X[0][:20]))))
    assert coverage == 0.5 and 0.0 <= p <= 1.0
    assert tissue.score_expression(artifact, "KIRC", {})[2] == 0.0


def test_scale_does_not_change_the_answer():
    artifact, X, genes = fitted_artifact()
    plain = tissue.score_expression(artifact, "KIRC", dict(zip(genes, map(float, X[0]))))
    scaled = tissue.score_expression(artifact, "KIRC", dict(zip(genes, map(lambda v: float(v) * 3 + 2, X[0]))))
    assert plain == scaled


def test_app_uses_the_new_model_and_refuses_low_coverage(monkeypatch):
    from backend.python.compute.tumor_intelligence import cancer_registry as registry
    artifact, X, genes = fitted_artifact()
    monkeypatch.setattr(registry, "_load_tissue_v2", lambda: artifact)
    monkeypatch.setattr(registry, "_tissue_test_metrics", lambda: METRICS)
    specialist = registry.CancerSpecialistRegistry
    result = specialist._tissue_call_v2("KIRC", dict(zip(genes, map(float, X[0]))))
    assert result["status"] == "success" and result["modelVersion"] == "v2"
    assert result["call"] in ("TUMOR", "NORMAL_TISSUE", "INDETERMINATE")
    assert result["validation"]["status"] == "met_criteria"
    assert specialist._tissue_call_v2("KIRC", dict(zip(genes[:20], map(float, X[0][:20]))))["status"] == "refused"
    assert specialist._tissue_call_v2("ACC", {}) is None


def test_detail_view_says_which_tissue_model_answers(monkeypatch):
    from backend.python.compute.tumor_intelligence import cancer_registry as registry
    artifact, _, _ = fitted_artifact()
    monkeypatch.setattr(registry, "_load_tissue_v2", lambda: artifact)
    monkeypatch.setattr(registry, "_tissue_test_metrics", lambda: METRICS)
    note = registry.CancerSpecialistRegistry._tissue_model_note("KIRC")
    assert note["version"] == "v2" and note["validation"]["status"] == "met_criteria"
    assert registry.CancerSpecialistRegistry._tissue_model_note("ACC") == {"version": "v1"}
