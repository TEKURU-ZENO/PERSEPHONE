"""Scoring for the CellGemma test, on synthetic data: fixed splits, the baseline's features, ridge, Spearman, the claim rule."""
import numpy as np
import pytest

from backend.python.compute.cell_response import gdsc_join as J
from backend.python.compute.cell_response import sensitivity as S


def test_splits_and_line_samples_are_fixed():
    drugs = [f"drug{i}" for i in range(400)]
    assert [S.split_of_drug(d) for d in drugs] == [S.split_of_drug(d) for d in drugs]
    assert 0.2 < np.mean([S.split_of_drug(d) == "test" for d in drugs]) < 0.4
    lines = [f"SIDM{i:05d}" for i in range(100)]
    assert S.lines_for("Osimertinib", lines, 10) == S.lines_for("Osimertinib", list(reversed(lines)), 10)
    assert S.lines_for("Osimertinib", lines, 10) != S.lines_for("Erlotinib", lines, 10)


def test_target_parsing_and_cna_regions():
    assert J.targets_of("PARP1, PARP2") == ["PARP1", "PARP2"]
    assert J.targets_of("EGFR") == ["EGFR"] and J.targets_of(None) == []
    assert J.cna_genes("gain.cnaPANCAN1..CCNE1.") == ("gain", ["CCNE1"])
    assert J.cna_genes("loss.cnaPANCAN4") == ("loss", [])


def test_baseline_features_use_only_targets_and_mutations():
    cna = [("gain.cnaPANCAN9..EGFR.", "gain", ["EGFR"]), ("loss.cnaPANCAN2..STK11.", "loss", ["STK11"])]
    line = {"EGFR_mut": 1.0, "KRAS_mut": 0.0, "gain.cnaPANCAN9..EGFR.": 1.0, "MSI_FACTOR": 0.0, "TISSUE_FACTOR": 5.0}
    x = S.baseline_features(["EGFR"], line, ["EGFR_mut", "KRAS_mut"], cna)
    assert x.tolist() == [1.0, 1.0, 0.0, 0.0, 1.0, 0.0]
    y = S.baseline_features(["PARP1"], line, ["EGFR_mut", "KRAS_mut"], cna)
    assert y[:3].tolist() == [0.0, 0.0, 0.0]


def test_ridge_recovers_a_linear_signal_and_alpha_is_chosen_by_drug():
    rng = np.random.default_rng(0)
    w = np.array([2.0, 0.0, -1.0])
    rows = {}
    for d in range(30):
        x = rng.integers(0, 2, size=(40, 3)).astype(float)
        rows[f"d{d}"] = (x, S.within_drug_z(x @ w + 0.1 * rng.normal(size=40)))
    alpha, scores = S.choose_alpha(rows)
    assert alpha in S.ALPHAS and scores[alpha] > 0.9
    coef = S.fit_ridge(np.vstack([r[0] for r in rows.values()]), np.concatenate([r[1] for r in rows.values()]), alpha)
    assert coef[1] > 0 and coef[3] < 0 and abs(coef[2]) < 0.2


def test_spearman_handles_ties_and_constants():
    assert S.drug_spearman([1, 2, 3], [3, 2, 1]) == -1.0
    assert S.drug_spearman([1, 1, 1], [3, 2, 1]) == 0.0


def test_claim_rule_and_bootstrap():
    assert S.claim({"low": 0.01, "high": 0.2}) == "better"
    assert S.claim({"low": -0.2, "high": -0.01}) == "worse"
    assert S.claim({"low": -0.01, "high": 0.2}) == "no difference shown"
    b = S.bootstrap_mean([0.1] * 20)
    assert b["estimate"] == b["low"] == b["high"] == 0.1 and b["drugs"] == 20


def test_residual_agreement():
    a = np.array([0.0, 1.0, -1.0, 0.5, 0.0])
    assert np.isclose(S.residual_agreement(a, a), 1.0)
    assert np.isclose(S.residual_agreement(a, -a), -1.0)
    assert S.residual_agreement(np.zeros(5), np.zeros(5)) == 0.0


@pytest.mark.skipif(not J.HALLMARK.exists(), reason="data/ is not in git; run scripts/fetch_open_datasets.py")
def test_proliferation_set_is_the_two_hallmarks():
    genes = J.proliferation_genes()
    assert 300 < len(genes) < 400 and "MKI67" in genes and "E2F1" in genes
