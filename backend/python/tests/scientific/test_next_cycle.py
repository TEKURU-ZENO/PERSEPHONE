"""
The next-cycle test's machinery, on synthetic data (no patient data): folds are fixed by patient key, pairs need
enough points on both sides, the population prior pulls a mixed-effects fit toward it, and the stack and its
patient-level scoring behave as the design describes.
"""
from pathlib import Path

import numpy as np

from backend.python.compute.clinical_validation.calibration import hybrid_ode as H
from backend.python.compute.clinical_validation.calibration import next_cycle as N
from backend.python.compute.clinical_validation.calibration.ias_loader import IASMeasurement, IASPatient


def _patient(points):
    """points: (cycle, elapsed day, PSA, on treatment)."""
    rows = [IASMeasurement(patient_id="s1", date="", cpa_dose=0.0, leuprolide_dose=0.0, psa=psa, testosterone=None,
                           cycle=cycle, treatment_status=tx, julian_days=day, elapsed_days=day)
            for cycle, day, psa, tx in points]
    return IASPatient(patient_id="s1", cohort="synthetic", filepath=Path("synthetic"), measurements=rows)


def _case(psa):
    psa = np.array(psa, dtype=float)
    t = np.linspace(0.0, 100.0, len(psa))
    return H.Case(patient_id="x", cohort="synthetic", split="train", params={}, K=200.0, K_leaky=200.0, v0=float(psa[0]),
                  schedule=[(0.0, 100.0, 1)], t_obs=t, psa_obs=psa, duration=100.0, lvcf=float(psa[0]))


CYCLE_1 = [(1, 0, 12.0, 1), (1, 30, 6.0, 1), (1, 60, 2.5, 1), (1, 90, 1.2, 1), (1, 150, 3.0, 0), (1, 210, 8.0, 0)]


def test_folds_and_early_stopping_are_fixed_by_patient_key():
    keys = [f"Bruchovsky_et_al:{i}" for i in range(300)]
    assert [N.fold_of(k) for k in keys] == [N.fold_of(k) for k in keys]
    assert {N.fold_of(k) for k in keys} == set(range(N.FOLDS))
    share = np.mean([N.early_stopping_patient(k) for k in keys])
    assert 0.1 < share < 0.3


def test_pairs_need_four_points_to_fit_and_two_to_score():
    two_next = [(2, 240, 9.0, 1), (2, 270, 4.0, 1)]
    assert N.pair_cycles(_patient(CYCLE_1 + two_next)) == [1]
    assert N.pair_cycles(_patient(CYCLE_1 + two_next[:1])) == []
    assert N.pair_cycles(_patient(CYCLE_1[:3] + two_next)) == []
    missing_psa = [(2, 240, None, 1), (2, 270, 4.0, 1)]
    assert N.pair_cycles(_patient(CYCLE_1 + missing_psa)) == []


def test_pairs_are_dropped_when_dates_go_backwards():
    backwards = [(1, 0, 12.0, 1), (1, 60, 6.0, 1), (1, 30, 2.5, 1), (1, 90, 1.2, 1), (2, 240, 9.0, 1), (2, 270, 4.0, 1)]
    assert N.pair_cycles(_patient(backwards)) == []


def test_population_prior_is_the_mean_and_spread_of_log_parameters():
    fits = [{n: 0.01 for n in N.PARAMS}, {n: 0.04 for n in N.PARAMS}]
    prior = N.population_prior(fits)
    for name in N.PARAMS:
        mean, sd = prior[name]
        assert np.isclose(mean, np.log(0.02))
        assert np.isclose(sd, np.log(2.0))
    same = N.population_prior([{n: 0.01 for n in N.PARAMS}] * 3)
    assert all(sd == 1e-3 for _, sd in same.values())


def test_a_tight_prior_pulls_the_mixed_effects_fit_to_the_population():
    patient = _patient(CYCLE_1)
    centre = {"alpha1": 0.02, "alpha2": 0.01, "ES": 0.08, "aRS": 1.5, "aSR": 1.5}
    tight = {n: (float(np.log(v)), 1e-3) for n, v in centre.items()}
    loose = {n: (float(np.log(v)), 50.0) for n, v in centre.items()}
    pulled = N.fit_mixed_effects(patient, 1, tight, restarts=2)
    free = N.fit_mixed_effects(patient, 1, loose, restarts=2)
    for name, value in centre.items():
        assert abs(np.log(pulled[name]) - np.log(value)) < 0.05
    assert pulled["f_R"] == H.FIXED_F_R
    assert any(abs(np.log(free[n]) - np.log(v)) > 0.05 for n, v in centre.items())


def test_stack_runs_from_the_single_exponential_to_the_ode():
    # The stack adds EPSILON (1e-4) inside the logs and does not take it back out, hence the tolerance.
    ode, se = np.array([4.0, 9.0]), np.array([1.0, 1.0])
    assert np.allclose(N.stack(ode, se, 1.0), ode, atol=1e-3)
    assert np.allclose(N.stack(ode, se, 0.0), se, atol=1e-3)
    assert np.allclose(N.stack(ode, se, 0.5), [2.0, 3.0], atol=1e-3)


def test_patient_mean_weights_patients_equally_not_pairs():
    assert N.patient_mean(["a", "a", "a", "b"], [1.0, 1.0, 1.0, 3.0]) == 2.0


def test_best_stack_weight_finds_the_better_forecast():
    case = _case([10.0, 5.0, 2.5, 1.25])
    right, wrong = case.psa_obs.copy(), case.psa_obs * 8.0
    weight, score = N.best_stack_weight(["a"], [right], [wrong], [case])
    assert weight == 1.0 and score < 1e-3
    weight, _ = N.best_stack_weight(["a"], [wrong], [right], [case])
    assert weight == 0.0
    # Errors of opposite sign and equal size in log-PSA cancel at an even mix.
    weight, score = N.best_stack_weight(["a"], [case.psa_obs * 2.0], [case.psa_obs / 2.0], [case])
    assert weight == 0.5 and score < 1e-3


def test_dates_are_checked_in_every_cycle():
    later = CYCLE_1 + [(2, 240, 9.0, 1), (2, 270, 4.0, 1), (3, 400, 5.0, 1), (3, 380, 6.0, 1)]
    assert H.dates_out_of_order(_patient(later))
    assert N.pair_cycles(_patient(later)) == []
