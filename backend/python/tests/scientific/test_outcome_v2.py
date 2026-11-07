"""
backend/python/tests/scientific/test_outcome_v2.py

Checks the survival signature and relapse features with fictional data and no files on disk.
"""

import numpy as np
import pandas as pd

from backend.python.compute.tumor_intelligence import outcome_v2 as outcome


def survival_data(seed=0, n=200, genes=60):
    """Fictional patients whose risk comes from gene 0 and age."""
    generator = np.random.default_rng(seed)
    X = generator.normal(0, 1, (n, genes)).astype(np.float32)
    age = generator.normal(60, 10, n)
    hazard = np.exp(1.5 * X[:, 0] + 0.02 * (age - 60))
    time = generator.exponential(1000 / hazard)
    censor = generator.exponential(1500, n)
    return X, age, np.minimum(time, censor) + 1.0, (time <= censor).astype(int)


def test_martingale_residuals_sum_to_about_zero():
    _, _, time, event = survival_data()
    assert abs(outcome.martingale_residuals(time, event).sum()) < 1e-6


def test_the_gene_that_matters_ranks_first():
    X, _, time, event = survival_data()
    assert outcome.rank_genes(X, time, event)[0] == 0


def test_a_silent_gene_does_not_crash_and_ranks_last():
    X, _, time, event = survival_data()
    X[:, 5] = 0.0
    order = outcome.rank_genes(X, time, event)
    assert np.isfinite(order).all()
    assert list(order).index(5) > 10


def test_signature_beats_age_on_new_patients_when_a_gene_matters():
    X, age, time, event = survival_data(seed=1)
    train, test = np.arange(140), np.arange(140, 200)
    model = outcome.fit_signature(X[train], age[train], time[train], event[train], 5, 10.0)
    base = outcome.fit_age_only(age[train], time[train], event[train])
    with_genes = outcome.concordance(time[test], event[test], outcome.signature_risk(model, X[test], age[test]))
    age_only = outcome.concordance(time[test], event[test], outcome.age_risk(base, age[test]))
    assert with_genes > age_only + 0.1


def test_missing_age_takes_the_training_median():
    X, age, time, event = survival_data()
    model = outcome.fit_signature(X, age, time, event, 5, 10.0)
    gap = age.copy()
    gap[0] = np.nan
    risk = outcome.signature_risk(model, X, gap)
    assert np.isfinite(risk).all()


def test_cycle1_features():
    days = np.array([0.0, 50.0, 100.0, 150.0])
    psa = np.array([10.0, np.nan, 1.0, 2.0])
    features = outcome.cycle1_features(days, psa)
    assert features["time_to_nadir"] == 100.0
    assert features["log_nadir"] == float(np.log(1.01))
    assert abs(features["decline_rate"] - (np.log(10.01) - np.log(1.01))) < 1e-9


def test_relapse_candidates_never_use_more_than_two_features():
    assert all(len(columns) <= 2 for columns in outcome.RELAPSE_CANDIDATES.values())


def test_leave_one_out_never_sees_the_patient_it_scores():
    generator = np.random.default_rng(0)
    X = generator.normal(0, 1, (40, 1))
    y = np.array([0, 1] * 20)
    flipped = y.copy()
    flipped[0] = 1 - flipped[0]
    assert outcome.leave_one_out_scores(X, y)[0] == outcome.leave_one_out_scores(X, flipped)[0]


def test_compare_relapse_reports_differences_and_transfer():
    generator = np.random.default_rng(0)
    n = 60
    y = np.array([1] * 20 + [0] * 40)
    table = pd.DataFrame({
        "cohort": ["Bruchovsky_et_al"] * 40 + ["Shaw_et_al"] * 20,
        "relapsed": generator.permutation(y),
        "log_nadir": generator.normal(0, 1, n), "time_to_nadir": generator.normal(100, 10, n),
        "decline_rate": generator.normal(1, 0.2, n), "log_baseline": generator.normal(2, 1, n),
    })
    table["log_nadir"] += table["relapsed"].astype(float) * 2
    result = outcome.compare_relapse_features(table)
    assert result["candidates"]["nadir"]["auroc"] > 0.8
    assert "difference_from_nadir" not in result["candidates"]["nadir"]
    assert "difference_from_nadir" in result["candidates"]["nadir_time"]
    assert "Bruchovsky_et_al to Shaw_et_al" in result["candidates"]["nadir"]["between_cohorts"]


def retired_section():
    clinical = {"feature_set": "clinical", "clinical_columns": ["age"], "clinical_median": np.array([60.0]), "clinical_std": np.array([10.0]), "clinical_beta": np.array([1.0])}
    genomic = {**clinical, "feature_set": "transcriptome", "gene_index": np.array([0]), "gene_mean": np.array([0.0]), "gene_std": np.array([1.0]), "gene_weights": np.array([100.0])}
    return {"status": "trained", "endpoint": "OS", "adds_to_clinical": True, "model": genomic, "clinical_model": clinical, "risk_reference": np.array([-1000.0, 1000.0]),
            "metrics": {"concordance_specialist": 0.9, "concordance_by_features": {"clinical": 0.6}}}


def test_retired_genomic_risk_ignores_genes_and_says_so(monkeypatch):
    from backend.python.compute.tumor_intelligence import cancer_registry as registry
    monkeypatch.setattr(registry, "_clinical_risk_reference", lambda code, endpoint: [-1.0, 0.0, 1.0, 2.0])
    specialist = registry.CancerSpecialistRegistry
    low = specialist._risk(retired_section(), np.array([-50.0]), {"age": 70}, [], "KIRC")
    high = specialist._risk(retired_section(), np.array([50.0]), {"age": 70}, [], "KIRC")
    assert low["riskPercentile"] == high["riskPercentile"] == 75.0
    assert low["featureSet"] == "clinical" and low["genomicRetired"] and "replicated" in low["notice"]
    assert low["concordance"] == 0.6 and low["addsToClinical"] is False


def test_clinical_only_cancers_are_unchanged(monkeypatch):
    from backend.python.compute.tumor_intelligence import cancer_registry as registry
    section = retired_section()
    section.update(adds_to_clinical=False, model=section["clinical_model"], risk_reference=np.array([0.0, 2.0]))
    result = registry.CancerSpecialistRegistry._risk(section, np.array([0.0]), {"age": 70}, [], "OV")
    assert "genomicRetired" not in result and result["riskPercentile"] == 50.0 and result["concordance"] == 0.9
