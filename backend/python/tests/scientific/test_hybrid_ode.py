"""
The hybrid neural ODE's machinery, on synthetic cases (no patient data): the split is fixed by ID, the RK4 grid
reproduces the Lotka–Volterra simulator with the correction off, the correction is bounded, and gradients flow.
"""
import numpy as np
import torch

from backend.python.compute.clinical_validation.calibration import hybrid_ode as H


class _P:
    def __init__(self, pid, cohort="Bruchovsky_et_al"):
        self.patient_id, self.cohort = pid, cohort


def _case(pid="x", duration=200.0, tx_switch=80.0):
    t = np.array([0.0, 20.0, 60.0, 100.0, 150.0, duration])
    params = {"alpha1": 0.03, "alpha2": 0.015, "ES": 0.06, "aSR": 1.5, "aRS": 1.2, "f_R": 0.01}
    case = H.Case(patient_id=pid, cohort="Bruchovsky_et_al", split="train", params=params, K=200.0, K_leaky=200.0, v0=10.0,
                  schedule=[(0.0, tx_switch, 1), (tx_switch, duration, 0)], t_obs=t, psa_obs=np.array([10.0, 6, 3, 2, 4, 9]),
                  duration=duration, lvcf=8.0)
    return case


def test_split_is_fixed_by_patient_id():
    assert H.split_of(_P("1")) == H.split_of(_P("1"))
    splits = {H.split_of(_P(str(i))) for i in range(200)}
    assert splits == {"train", "val", "test"}


def test_grid_matches_the_lotka_volterra_simulator_with_the_correction_off():
    cases = [_case("a"), _case("b", duration=300.0, tx_switch=120.0)]
    check = H.integrator_check(cases)
    assert check["passed"], check


def test_correction_is_bounded_and_trainable():
    model = H.Correction()
    z = torch.randn(50, 4) * 10
    assert float(model(z).abs().max()) <= 1.0
    batch = H.Batch([_case("a"), _case("b")])
    loss = batch.loss(model)
    loss.backward()
    assert all(p.grad is not None and torch.isfinite(p.grad).all() for p in model.parameters())


def test_metrics_score_from_the_second_point():
    case = _case()
    perfect = H.metrics(case, case.psa_obs.copy())
    assert perfect["log_psa_rmse"] == 0.0
    off_first_only = case.psa_obs.copy()
    off_first_only[0] = 1000.0
    assert H.metrics(case, off_first_only)["log_psa_rmse"] == 0.0
