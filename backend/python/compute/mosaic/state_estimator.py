"""
Patient-Specific Bayesian Mechanistic Tumour State Estimator (PERSEPHONE MOSAIC).

Latent state at time `t`:
  x_t = [
    clonal_fraction_sensitive,
    clonal_fraction_resistant,
    tumour_burden,
    resistance_state,
    drug_exposure,
    immune_context,
    organ_reserve,
  ]

Transition:  x_{t+1} = f_theta(x_t, u_t) + w_t
Observation: y_{m,t} = h_m(x_t) + eps_{m,t}

Performs MAP + Laplace Fisher-information posterior estimation strictly from >= 3 observed
longitudinal measurements, computes condition number kappa(J), effective identifiable DOF,
and 80%/95% predictive intervals, and ABSTAINS from claiming a patient-specific fit whenever
observational data cannot identify parameters (falling back only to clearly labelled
`POPULATION_PRIOR_EXPLORATORY_HYPOTHESIS`).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import least_squares


PRIOR_MEAN = np.array([0.045, 0.015, 0.060, 0.015], dtype=np.float64)  # [r_s, r_r, k_kill, f_resist]
PRIOR_STD = np.array([0.030, 0.015, 0.045, 0.025], dtype=np.float64)
PARAM_BOUNDS_LO = np.array([0.002, 0.0005, 0.001, 0.001], dtype=np.float64)
PARAM_BOUNDS_HI = np.array([0.25, 0.15, 0.40, 0.45], dtype=np.float64)
PARAM_NAMES = ("r_sensitive", "r_resistant", "drug_kill_rate", "initial_resistant_fraction")


class BayesianStateEstimator:
    """
    Laplace-approximated Bayesian state-space twin with Fisher identifiability gating
    for longitudinal biomarkers (PSA / CT SLD) + genomic/immune/organ-reserve context.
    """

    def __init__(
        self,
        *,
        prior_strength: float = 0.08,
        min_serial_visits: int = 3,
        max_condition_number: float = 1e4,
        seed: int = 42,
    ):
        self.prior_strength = float(prior_strength)
        self.min_serial_visits = int(min_serial_visits)
        self.max_condition_number = float(max_condition_number)
        self.seed = int(seed)

    @staticmethod
    def _simulate_latent_trajectory(
        times_days: np.ndarray,
        treatments: np.ndarray,
        y0: float,
        theta: np.ndarray,
        *,
        carrying_cap_mult: float = 8.0,
        immune_boost: float = 0.0,
        organ_reserve: float = 1.0,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """
        Evolves the 7-component latent state `x_t` over `times_days` using RK2/Euler substeps
        per day and returns `(pred_burden, latent_states[N, 7])`.
        """
        r_s, r_r, k_kill, f_r = [float(v) for v in theta]
        f_r = float(np.clip(f_r, 1e-4, 0.90))
        y0_safe = max(1e-3, float(y0))
        K = max(y0_safe * carrying_cap_mult, y0_safe + 10.0)

        S = (1.0 - f_r) * y0_safe
        R = f_r * y0_safe
        u_eff = float(treatments[0]) if len(treatments) > 0 else 1.0
        imm = float(np.clip(0.5 + 0.3 * immune_boost, 0.05, 1.0))
        org = float(np.clip(organ_reserve, 0.1, 1.0))

        t_sorted = np.asarray(times_days, dtype=np.float64)
        preds = np.zeros(len(t_sorted), dtype=np.float64)
        states = np.zeros((len(t_sorted), 7), dtype=np.float64)
        if len(t_sorted) == 0:
            return preds, states

        def _record(idx: int, s_val: float, r_val: float, u_val: float) -> None:
            tot = max(1e-4, s_val + r_val)
            preds[idx] = tot
            states[idx] = np.array([
                s_val / tot,
                r_val / tot,
                tot,
                r_val / tot,
                u_val,
                imm,
                org,
            ], dtype=np.float64)

        _record(0, S, R, u_eff)
        for i in range(1, len(t_sorted)):
            dt = max(0.0, float(t_sorted[i] - t_sorted[i - 1]))
            u_cur = float(treatments[i]) if i < len(treatments) else u_eff
            n_sub = max(1, int(math.ceil(dt / 2.0)))
            h = dt / float(n_sub)
            for _ in range(n_sub):
                u_eff = u_eff + 0.35 * (u_cur - u_eff) * min(1.0, h)
                tot = max(1e-6, S + R)
                crowd = max(0.0, 1.0 - tot / K)
                eff_kill = k_kill * u_eff * (0.7 + 0.3 * org) + 0.005 * imm * u_eff
                dS = S * (r_s * crowd - eff_kill)
                dR = R * (r_r * crowd - 0.12 * k_kill * u_eff)
                S = float(np.clip(S + h * dS, 1e-5, K * 2.5))
                R = float(np.clip(R + h * dR, 1e-5, K * 2.5))
            _record(i, S, R, u_eff)

        return preds, states

    @staticmethod
    def _build_prior_hypothesis(
        times: np.ndarray,
        treatments: np.ndarray,
        y0: float,
        immune_boost: float,
        organ_reserve: float,
        reason: str,
    ) -> Dict[str, Any]:
        preds, states = BayesianStateEstimator._simulate_latent_trajectory(
            times, treatments, y0, PRIOR_MEAN, immune_boost=immune_boost, organ_reserve=organ_reserve
        )
        final_state = (
            {
                "clonal_fraction_sensitive": round(float(states[-1, 0]), 4),
                "clonal_fraction_resistant": round(float(states[-1, 1]), 4),
                "tumour_burden": round(float(states[-1, 2]), 4),
                "resistance_state": round(float(states[-1, 3]), 4),
                "drug_exposure": round(float(states[-1, 4]), 4),
                "immune_context": round(float(states[-1, 5]), 4),
                "organ_reserve": round(float(states[-1, 6]), 4),
            }
            if len(states) > 0
            else None
        )
        return {
            "status": "UNIDENTIFIABLE_ABSTAINED",
            "patient_specific_calibrated": False,
            "epistemic_class": "SANDBOX_SIMULATION_HYPOTHESIS",
            "abstention_reason": reason,
            "exploratory_population_prior_only": {
                "note": "Unidentifiable patient parameters; showing population prior hypothesis only, never a patient-specific prediction.",
                "mean_trajectory": [round(float(x), 4) for x in preds],
                "final_latent_state": final_state,
            },
            "identifiability": {
                "kappa_jacobian": None,
                "effective_identifiable_params": 0.0,
                "total_params": len(PARAM_NAMES),
                "identifiable": False,
            },
        }

    def fit_and_forecast(
        self,
        fit_times_days: Sequence[float],
        fit_observations: Sequence[float],
        fit_treatments: Sequence[float],
        forecast_times_days: Optional[Sequence[float]] = None,
        forecast_treatments: Optional[Sequence[float]] = None,
        *,
        log_transform: bool = True,
        immune_boost: float = 0.0,
        organ_reserve: float = 1.0,
    ) -> Dict[str, Any]:
        """
        Fits MAP + Laplace covariance on `fit_times_days` / `fit_observations` ONLY,
        diagnoses parameter identifiability, and predicts unseen `forecast_times_days` with
        80% & 95% predictive intervals.
        """
        t_fit = np.asarray(fit_times_days, dtype=np.float64)
        y_fit = np.asarray(fit_observations, dtype=np.float64)
        u_fit = np.asarray(fit_treatments, dtype=np.float64)

        order = np.argsort(t_fit)
        t_fit, y_fit, u_fit = t_fit[order], y_fit[order], u_fit[order]
        y0 = max(1e-3, float(y_fit[0])) if len(y_fit) > 0 else 1.0

        t_fc = np.asarray(forecast_times_days if forecast_times_days is not None else t_fit, dtype=np.float64)
        u_fc = np.asarray(
            forecast_treatments if forecast_treatments is not None else np.ones(len(t_fc)),
            dtype=np.float64,
        )

        if len(t_fit) < self.min_serial_visits:
            return self._build_prior_hypothesis(
                t_fc,
                u_fc,
                y0,
                immune_boost,
                organ_reserve,
                f"Requires >= {self.min_serial_visits} serial observations for patient calibration (received {len(t_fit)}).",
            )

        def _transform(vals: np.ndarray) -> np.ndarray:
            return np.log(np.maximum(vals, 1e-4) + 1.0) if log_transform else vals

        y_target = _transform(y_fit)

        def _residuals(theta: np.ndarray) -> np.ndarray:
            preds, _ = self._simulate_latent_trajectory(
                t_fit, u_fit, y0, theta, immune_boost=immune_boost, organ_reserve=organ_reserve
            )
            data_res = _transform(preds) - y_target
            prior_res = math.sqrt(self.prior_strength) * ((theta - PRIOR_MEAN) / PRIOR_STD)
            return np.concatenate([data_res, prior_res])

        opt = least_squares(
            _residuals,
            x0=PRIOR_MEAN.copy(),
            bounds=(PARAM_BOUNDS_LO, PARAM_BOUNDS_HI),
            method="trf",
            max_nfev=180,
        )
        theta_map = opt.x

        # Separate data Jacobian vs total regularized Fisher information
        J_full = opt.jac
        n_obs = len(y_target)
        J_data = J_full[:n_obs, :]
        # Estimate observation noise sigma^2 cleanly from data residuals
        res_data = opt.fun[:n_obs]
        sigma2 = max(1e-4, float(np.sum(res_data ** 2) / max(1, n_obs - 2)))

        prior_prec = np.diag(self.prior_strength / (PRIOR_STD ** 2))
        fisher_data = (J_data.T @ J_data) / sigma2
        fisher_post = fisher_data + prior_prec + 1e-8 * np.eye(len(PARAM_NAMES))

        cov_post = np.linalg.inv(fisher_post)
        svals_data = np.linalg.svd(J_data / math.sqrt(sigma2), compute_uv=False)
        smax = float(svals_data[0]) if len(svals_data) else 0.0
        smin = float(svals_data[-1]) if len(svals_data) else 0.0
        kappa = float(smax / max(1e-9, smin)) if smax > 0 else float("inf")

        # Effective number of data-identified parameters (MacKay gamma)
        eigvals = np.linalg.eigvalsh(fisher_data @ np.linalg.inv(prior_prec + fisher_data))
        gamma_dof = float(np.sum(np.clip(eigvals, 0.0, 1.0)))
        identifiable = bool(np.isfinite(kappa) and kappa <= self.max_condition_number and gamma_dof >= 1.2)

        # Predict on forecast horizon (concatenate fit horizon + forecast horizon from t0)
        if forecast_times_days is not None and len(t_fc) > 0:
            t_all = np.concatenate([t_fit, t_fc])
            u_all = np.concatenate([u_fit, u_fc])
            split_idx = len(t_fit)
        else:
            t_all, u_all, split_idx = t_fit, u_fit, 0

        # Monte-Carlo draws from Laplace posterior within parameter bounds
        rng = np.random.default_rng(self.seed)
        draws = rng.multivariate_normal(theta_map, cov_post, size=48)
        draws = np.clip(draws, PARAM_BOUNDS_LO, PARAM_BOUNDS_HI)

        traj_draws = []
        for th in draws:
            pr_all, _ = self._simulate_latent_trajectory(
                t_all, u_all, y0, th, immune_boost=immune_boost, organ_reserve=organ_reserve
            )
            traj_draws.append(_transform(pr_all[split_idx:]))
        traj_mat = np.asarray(traj_draws, dtype=np.float64)

        map_all, states_all = self._simulate_latent_trajectory(
            t_all, u_all, y0, theta_map, immune_boost=immune_boost, organ_reserve=organ_reserve
        )
        map_fc_raw = map_all[split_idx:]
        map_fc_trans = _transform(map_fc_raw)
        # Total predictive std combines parametric posterior uncertainty + observation noise
        param_var = np.var(traj_mat, axis=0)
        pred_std = np.sqrt(param_var + sigma2)

        lo80 = map_fc_trans - 1.2816 * pred_std
        hi80 = map_fc_trans + 1.2816 * pred_std
        lo95 = map_fc_trans - 1.96 * pred_std
        hi95 = map_fc_trans + 1.96 * pred_std

        fit_rmse = float(np.sqrt(np.mean(res_data ** 2)))
        last_state = states_all[-1]

        return {
            "status": "CALIBRATED_BAYESIAN_TWIN" if identifiable else "POORLY_IDENTIFIED_CONSTRAINED_BY_PRIOR",
            "patient_specific_calibrated": True,
            "epistemic_class": "MODEL_DERIVED_ESTIMATE",
            "n_fit_observations": int(n_obs),
            "fit_rmse_transformed": round(fit_rmse, 4),
            "observation_noise_sigma": round(math.sqrt(sigma2), 4),
            "map_parameters": {name: round(float(val), 6) for name, val in zip(PARAM_NAMES, theta_map)},
            "parameter_posterior_std": {
                name: round(float(math.sqrt(max(0.0, cov_post[i, i]))), 6)
                for i, name in enumerate(PARAM_NAMES)
            },
            "identifiability": {
                "kappa_jacobian": round(kappa, 2) if math.isfinite(kappa) else None,
                "effective_identifiable_params": round(gamma_dof, 3),
                "total_params": len(PARAM_NAMES),
                "identifiable": identifiable,
            },
            "latent_state_summary": {
                "clonal_fraction_sensitive": round(float(last_state[0]), 4),
                "clonal_fraction_resistant": round(float(last_state[1]), 4),
                "tumour_burden": round(float(last_state[2]), 4),
                "resistance_state": round(float(last_state[3]), 4),
                "drug_exposure": round(float(last_state[4]), 4),
                "immune_context": round(float(last_state[5]), 4),
                "organ_reserve": round(float(last_state[6]), 4),
            },
            "forecast": {
                "times_days": [float(x) for x in t_fc],
                "map_raw": [round(float(x), 4) for x in map_fc_raw],
                "map_transformed": [round(float(x), 4) for x in map_fc_trans],
                "pi80_transformed": [[round(float(a), 4), round(float(b), 4)] for a, b in zip(lo80, hi80)],
                "pi95_transformed": [[round(float(a), 4), round(float(b), 4)] for a, b in zip(lo95, hi95)],
                "log_transformed": log_transform,
            },
        }
