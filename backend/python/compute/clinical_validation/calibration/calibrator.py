"""
Patient Trajectory Parameter Calibrator.
Fixes the half-day step double-dosing bug (`(int(day) % 7 == 0) and (day == int(day))`)
and refuses clinical parameter claims when fewer than 3 serial observations exist.
"""
import numpy as np
from backend.python.compute.simulation.solvers.rk4 import rk4_step
from backend.python.compute.simulation.core.simulator import system_derivatives
from backend.python.compute.clinical_validation.calibration.optimizers.lbfgsb import LBFGSBOptimizer
from backend.python.compute.clinical_validation.parameters.registry import ParameterRegistry


def evaluate_sim_mse(params, days, true_vols, patient):
    """
    Integrates RK4 steps and computes mean squared error between simulated and observed volumes.
    """
    K_val, a1, a2 = params
    es, er, ke, beta, gamma = 0.16, 0.015, 0.15, 0.25, 0.10
    h = 0.5

    p_params = getattr(patient, "model_params", None) or {}
    if true_vols:
        v0 = float(true_vols[0])
        fr = float(p_params.get("f_R", 0.01))
        SS_init = float(p_params.get("SS_init", v0 * (1.0 - fr)))
        SR_init = float(p_params.get("SR_init", v0 * fr))
    else:
        SS_init = float(p_params.get("SS_init", 80.0))
        SR_init = float(p_params.get("SR_init", 2.0))

    state = [SS_init, SR_init, 0.0, 0.0]
    simulated_vols = {0.0: state[0] + state[1]}
    t = 0.0
    max_day = max(days) if days else 0
    steps = int(max_day / h)

    for step in range(1, steps + 1):
        day = step * h
        # Exact integer-day dosing check: prevents double-dosing at day=7.0 and day=7.5 when h=0.5
        is_dosing_day = (int(t) % 7 == 0) and (t - int(t) == 0.0)
        dose = 10.0 if is_dosing_day else 0.0
        state = rk4_step(
            system_derivatives, t, state, h,
            a1, a2, K_val, es, er, ke, beta, gamma, dose
        )
        t = day
        if int(day) == day:
            simulated_vols[int(day)] = state[0] + state[1]

    sse = 0.0
    for d, true_val in zip(days, true_vols):
        sim_val = simulated_vols.get(d, simulated_vols[max(simulated_vols.keys())])
        sse += (sim_val - true_val) ** 2

    return sse / max(1, len(days))


def fit_patient_parameters(patient, empirical_data, require_identifiable: bool = False):
    """
    Estimates mechanistic parameters from observed longitudinal measurements.
    Refuses estimation when fewer than 3 serial observations are supplied.
    """
    if not empirical_data or len(empirical_data) < 3:
        if require_identifiable:
            raise ValueError(
                f"Cannot calibrate patient-specific tumour parameters from {len(empirical_data or [])} "
                "observation(s); at least 3 serial measurements are required."
            )
        return {
            "success": False,
            "status": "INSUFFICIENT_OBSERVATIONS",
            "reason": f"At least 3 serial measurements are required (got {len(empirical_data or [])}).",
            "calibratedParams": None,
            "mse": None,
        }

    days = [pt["day"] for pt in empirical_data]
    true_vols = [pt["volume"] for pt in empirical_data]

    param_keys = ["K", "alpha1", "alpha2"]
    bounds = ParameterRegistry.get_bounds(param_keys)
    initials = ParameterRegistry.get_initials(param_keys)

    cost_func = lambda p: evaluate_sim_mse(p, days, true_vols, patient)
    optimizer = LBFGSBOptimizer()
    fit_res = optimizer.minimize(cost_func, initials, bounds)
    fit_params = fit_res["x"]

    at_bounds = []
    for k, val, (lo, hi) in zip(param_keys, fit_params, bounds):
        if abs(val - lo) <= 1e-4 * max(1.0, abs(lo)) or abs(val - hi) <= 1e-4 * max(1.0, abs(hi)):
            at_bounds.append(k)

    return {
        "success": bool(fit_res["success"]),
        "calibratedParams": {
            "K": round(float(fit_params[0]), 2),
            "alpha1": round(float(fit_params[1]), 4),
            "alpha2": round(float(fit_params[2]), 4),
        },
        "parameters_at_bounds": at_bounds,
        "identifiability_warning": (
            f"Parameters {at_bounds} hit optimization bounds; confidence intervals are not estimable."
            if at_bounds else None
        ),
        "mse": round(float(fit_res["fun"]), 4),
    }
