"""
backend/python/tests/scientific/test_cancer_typer.py

Checks the parts of the cancer typing model that can go wrong without any data on disk: ranks ignore
scale, held-out cohorts never influence a fit, and the uncertain threshold follows its fixed rule.
"""

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts"))

from backend.python.compute.tumor_intelligence import cancer_typer as typer
from backend.python.compute.tumor_intelligence.genomic_data import EXTERNAL_PROJECTS

N_GENES = 40


def synthetic(seed=0):
    """Fictional data: two classes across a training cohort and two other cohorts, one on a shifted scale."""
    generator = np.random.default_rng(seed)
    rows, labels, cohorts = [], [], []
    for cohort, shift in ((typer.TCGA, 0.0), ("A", 3.0), ("B", 0.0)):
        for label in (0, 1):
            base = generator.normal(5, 1, (30, N_GENES))
            base[:, label * 10:label * 10 + 10] += 4
            rows.append(base + shift)
            labels += [label] * 30
            cohorts += [cohort] * 30
    return np.vstack(rows).astype(np.float32), np.array(labels), np.array(cohorts)


def test_ranks_ignore_scale_and_keep_order():
    values = np.array([[1.0, 5.0, 3.0, 2.0]], dtype=np.float32)
    ranks = typer.within_sample_ranks(values)
    assert list(np.argsort(ranks[0])) == [0, 3, 2, 1]
    assert ranks.min() == 0.0 and ranks.max() == 1.0
    assert np.array_equal(typer.within_sample_ranks(values * 3 + 7), ranks)
    assert np.array_equal(typer.within_sample_ranks(np.log2(values + 1)), ranks)


def test_unmeasured_genes_rank_lowest():
    ranks = typer.within_sample_ranks(np.array([[np.nan, 5.0, 3.0]], dtype=np.float32))
    assert ranks[0, 0] == 0.0


def test_gene_choice_uses_only_the_rows_given():
    X, _, _ = synthetic()
    X = X.copy()
    X[:60, 0] = 0.0  # no variance in these rows
    X[60:, 0] = np.linspace(0, 100, len(X) - 60)
    assert 0 not in typer.top_variable_genes(X, np.arange(60), typer.LOG, count=5)
    assert 0 in typer.top_variable_genes(X, np.arange(60, len(X)), typer.LOG, count=5)


def test_leave_one_cohort_out_never_trains_on_the_held_out_cohort(monkeypatch):
    X, y, cohorts = synthetic()
    tumor = np.ones(len(y), dtype=bool)
    trained_on = []
    real_fit = typer.fit_model

    def spy(matrix, rows, labels, config, seed):
        trained_on.append(set(cohorts[rows]))
        return real_fit(matrix, rows, labels, config, seed)

    monkeypatch.setattr(typer, "fit_model", spy)
    config = typer.Config(typer.LOG, "all", 5)
    monkeypatch.setattr(typer.top_variable_genes, "__defaults__", (20, 2000))
    rows, probabilities = typer.leave_one_cohort_out(X, y, cohorts, tumor, config, 2, 42)
    assert trained_on == [{typer.TCGA, "B"}, {typer.TCGA, "A"}]
    assert set(cohorts[rows]) == {"A", "B"}
    assert probabilities.shape == (len(rows), 2)


def test_tcga_only_config_trains_once_on_tcga(monkeypatch):
    X, y, cohorts = synthetic()
    trained_on = []
    real_fit = typer.fit_model

    def spy(matrix, rows, labels, config, seed):
        trained_on.append(set(cohorts[rows]))
        return real_fit(matrix, rows, labels, config, seed)

    monkeypatch.setattr(typer, "fit_model", spy)
    monkeypatch.setattr(typer.top_variable_genes, "__defaults__", (20, 2000))
    typer.leave_one_cohort_out(X, y, cohorts, np.ones(len(y), dtype=bool), typer.Config(typer.LOG, "tcga", 5), 2, 42)
    assert trained_on == [{typer.TCGA}]


def test_ranks_survive_a_scale_shift_better_than_raw_values(monkeypatch):
    X, y, cohorts = synthetic()
    ranks = (typer.within_sample_ranks(X) * typer.RANK_SCALE).astype(np.uint16)
    train = np.where(cohorts == typer.TCGA)[0]
    shifted = np.where(cohorts == "A")[0]
    monkeypatch.setattr(typer.top_variable_genes, "__defaults__", (30, 2000))
    config = typer.Config(typer.RANK, "tcga", 5)
    fitted = typer.fit_model(ranks, train, y, config, 42)
    probabilities = typer.predict_model(ranks, shifted, config, *fitted, 2)
    assert typer.mean_cancer_recall(probabilities, y[shifted]) > 0.95


def test_threshold_is_the_lowest_reaching_the_target():
    probabilities = np.array([[0.95, 0.05]] * 9 + [[0.55, 0.45]] * 9)
    y = np.array([0] * 9 + [1] * 9)
    choice = typer.choose_threshold(probabilities, y)
    assert choice["reached_target"]
    assert 0.55 < choice["threshold"] <= 0.95
    assert choice["accuracy"] >= typer.UNCERTAIN_TARGET_ACCURACY
    assert choice["answered"] == 0.5


def test_threshold_reports_when_the_target_cannot_be_reached():
    probabilities = np.array([[0.9, 0.1]] * 10)
    y = np.array([0] * 5 + [1] * 5)
    choice = typer.choose_threshold(probabilities, y)
    assert not choice["reached_target"]
    assert choice["accuracy"] == 0.5


def test_probabilities_sum_to_one_with_classes_never_seen_at_zero(monkeypatch):
    X, y, cohorts = synthetic()
    ranks = (typer.within_sample_ranks(X) * typer.RANK_SCALE).astype(np.uint16)
    train = np.where(cohorts == typer.TCGA)[0]
    monkeypatch.setattr(typer.top_variable_genes, "__defaults__", (30, 2000))
    config = typer.Config(typer.RANK, "tcga", 5)
    columns, genome, model = typer.fit_model(ranks, train, y, config, 42)
    coef = np.vstack([-model.coef_, model.coef_]) if model.coef_.shape[0] == 1 else model.coef_
    intercept = np.concatenate([-model.intercept_, model.intercept_]) if model.intercept_.shape[0] == 1 else model.intercept_
    artifact = {"transform": typer.RANK, "columns": columns, "genome": genome, "coef": coef, "intercept": intercept,
                "classes": ["X", "Y", "Z"], "model_classes": model.classes_}
    output = typer.typer_probabilities(artifact, X[:6])
    assert np.allclose(output.sum(axis=1), 1.0)
    assert np.all(output[:, 2] == 0.0)


def test_training_never_names_a_test_cohort():
    source = (ROOT / "backend/python/compute/tumor_intelligence/cancer_typer.py").read_text(encoding="utf-8")
    for project in ("CMI-MBC", "CMI-MPC", "WCDT-MCRPC", "NCICCR-DLBCL", "CGCI-HTMCP-DLBCL", "CTSP-DLBCL1", "CDDP_EAGLE-1", "EXCEPTIONAL_RESPONDERS-ER"):
        assert project not in source
        assert project not in EXTERNAL_PROJECTS


def test_design_file_names_the_rules_for_the_run():
    design = (ROOT / "research/preregistration/cancer_typing_v2.md").read_text(encoding="utf-8")
    assert "The test runs once" in design
    assert "interval excludes zero" in design
