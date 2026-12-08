"""
Target-Trial Emulation & Cross-Fitted Doubly-Robust Causal Treatment-Effect Estimator (MOSAIC).

Strictly separates:
- Prognostic Risk: `P(Y | X)`
- Causal Treatment Contrast: `tau(X) = E[Y(1) - Y(0) | X]`
under explicit positivity/overlap diagnostics, VanderWeele E-value confounding sensitivity analysis,
and abstention whenever positivity or arm sample support fails.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.model_selection import KFold, StratifiedKFold
from sklearn.preprocessing import StandardScaler


@dataclass(frozen=True)
class TargetTrialProtocol:
    study_name: str
    eligibility_criteria: str
    treatment_strategy_1: str
    treatment_strategy_0: str
    assignment_procedure: str
    time_zero: str
    followup_window: str
    outcome_definition: str
    censoring_rule: str
    target_estimand: str = "ATE_and_CATE"
    is_randomized: bool = False
    negative_control_outcome: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def compute_e_value(risk_ratio_or_or_like: float) -> float:
    """
    VanderWeele & Ding (2017) E-value for unmeasured confounding strength on risk-ratio scale:
    `E = RR + sqrt(RR * (RR - 1))` (with inversion for protective ratios `RR < 1`).
    """
    rr = float(risk_ratio_or_or_like)
    if not math.isfinite(rr) or rr <= 0:
        return 1.0
    if rr < 1.0:
        rr = 1.0 / max(1e-6, rr)
    return float(rr + math.sqrt(max(0.0, rr * (rr - 1.0))))


class CausalTreatmentEffectEstimator:
    """
    Cross-fitted Doubly-Robust Augmented Inverse Probability Weighting (AIPW) estimator
    paired with explicit positivity/overlap abstention gates and confounding E-values.
    """

    def __init__(
        self,
        protocol: TargetTrialProtocol,
        *,
        n_folds: int = 5,
        propensity_clip: Tuple[float, float] = (0.05, 0.95),
        min_overlap_fraction: float = 0.80,
        min_per_arm: int = 15,
        random_state: int = 42,
    ):
        self.protocol = protocol
        self.n_folds = int(n_folds)
        self.propensity_clip = propensity_clip
        self.min_overlap_fraction = float(min_overlap_fraction)
        self.min_per_arm = int(min_per_arm)
        self.random_state = int(random_state)

        self._scaler: Optional[StandardScaler] = None
        self._prop_full: Optional[LogisticRegression] = None
        self._mu1_full: Any = None
        self._mu0_full: Any = None
        self._cate_ridge: Optional[Ridge] = None
        self._binary_outcome: bool = True
        self._fitted_summary: Optional[Dict[str, Any]] = None

    @staticmethod
    def _fit_outcome_model(X_arm: np.ndarray, y_arm: np.ndarray, binary: bool, seed: int):
        if binary and len(np.unique(y_arm)) >= 2:
            return LogisticRegression(C=1.0, max_iter=1000, random_state=seed).fit(X_arm, y_arm)
        return Ridge(alpha=5.0, random_state=seed).fit(X_arm, y_arm)

    @staticmethod
    def _predict_outcome(model: Any, X: np.ndarray, binary: bool) -> np.ndarray:
        if hasattr(model, "predict_proba"):
            return model.predict_proba(X)[:, 1].astype(np.float64)
        pred = model.predict(X).astype(np.float64)
        return np.clip(pred, 0.0, 1.0) if binary else pred

    def fit_and_estimate(
        self,
        X: np.ndarray,
        treatment: np.ndarray,
        outcome: np.ndarray,
        *,
        negative_control_y: Optional[np.ndarray] = None,
        binary_outcome: Optional[bool] = None,
    ) -> Dict[str, Any]:
        X_arr = np.asarray(X, dtype=np.float64)
        a_arr = np.asarray(treatment, dtype=int).ravel()
        y_arr = np.asarray(outcome, dtype=np.float64).ravel()

        n = len(a_arr)
        n1 = int(np.sum(a_arr == 1))
        n0 = int(np.sum(a_arr == 0))
        if n < 2 * self.min_per_arm or n1 < self.min_per_arm or n0 < self.min_per_arm:
            return {
                "status": "ABSTAINED_INSUFFICIENT_ARM_SUPPORT",
                "abstained": True,
                "protocol": self.protocol.to_dict(),
                "n_total": int(n),
                "n_treated": n1,
                "n_control": n0,
                "ate_estimate": None,
            }

        if binary_outcome is None:
            uniq = set(np.unique(y_arr).tolist())
            binary_outcome = uniq.issubset({0.0, 1.0})
        self._binary_outcome = bool(binary_outcome)

        k_eff = min(self.n_folds, max(2, min(n1, n0) // 2))
        skf = StratifiedKFold(n_splits=k_eff, shuffle=True, random_state=self.random_state)

        e_hat = np.zeros(n, dtype=np.float64)
        mu1_hat = np.zeros(n, dtype=np.float64)
        mu0_hat = np.zeros(n, dtype=np.float64)
        mu_prog_hat = np.zeros(n, dtype=np.float64)

        for tr_idx, te_idx in skf.split(X_arr, a_arr):
            sc = StandardScaler()
            X_tr_s = sc.fit_transform(X_arr[tr_idx])
            X_te_s = sc.transform(X_arr[te_idx])
            a_tr, y_tr = a_arr[tr_idx], y_arr[tr_idx]

            # Propensity score e(X) = P(A=1 | X)
            prop = LogisticRegression(C=1.0, max_iter=1000, random_state=self.random_state)
            prop.fit(X_tr_s, a_tr)
            e_hat[te_idx] = prop.predict_proba(X_te_s)[:, 1]

            # Outcome regressions mu_1(X), mu_0(X) and marginal prognostic risk P(Y | X)
            m1 = self._fit_outcome_model(X_tr_s[a_tr == 1], y_tr[a_tr == 1], self._binary_outcome, self.random_state)
            m0 = self._fit_outcome_model(X_tr_s[a_tr == 0], y_tr[a_tr == 0], self._binary_outcome, self.random_state)
            m_prog = self._fit_outcome_model(X_tr_s, y_tr, self._binary_outcome, self.random_state)

            mu1_hat[te_idx] = self._predict_outcome(m1, X_te_s, self._binary_outcome)
            mu0_hat[te_idx] = self._predict_outcome(m0, X_te_s, self._binary_outcome)
            mu_prog_hat[te_idx] = self._predict_outcome(m_prog, X_te_s, self._binary_outcome)

        lo, hi = self.propensity_clip
        overlap_mask = (e_hat >= lo) & (e_hat <= hi)
        overlap_fraction = float(np.mean(overlap_mask))
        positivity_ok = overlap_fraction >= self.min_overlap_fraction

        e_clip = np.clip(e_hat, lo, hi)
        # Doubly-Robust AIPW pseudo-outcome psi_i
        psi = (mu1_hat - mu0_hat) + (a_arr / e_clip) * (y_arr - mu1_hat) - ((1 - a_arr) / (1.0 - e_clip)) * (y_arr - mu0_hat)

        ate = float(np.mean(psi))
        se = float(np.std(psi, ddof=1) / math.sqrt(max(1, n)))
        ci95 = [round(ate - 1.96 * se, 5), round(ate + 1.96 * se, 5)]

        # Marginal risk means & approximate risk ratio for E-value confounding bound
        mean_y1_adj = float(np.clip(np.mean(mu1_hat + (a_arr / e_clip) * (y_arr - mu1_hat)), 1e-4, 0.9999)) if self._binary_outcome else float(np.mean(mu1_hat))
        mean_y0_adj = float(np.clip(np.mean(mu0_hat + ((1 - a_arr) / (1.0 - e_clip)) * (y_arr - mu0_hat)), 1e-4, 0.9999)) if self._binary_outcome else float(np.mean(mu0_hat))
        rr_approx = (mean_y1_adj / max(1e-4, mean_y0_adj)) if self._binary_outcome else math.exp(ate / max(1e-4, float(np.std(y_arr))))
        e_val = compute_e_value(rr_approx)

        # Negative-control falsification outcome check (should show ~0 causal effect)
        nc_summary: Optional[Dict[str, Any]] = None
        if negative_control_y is not None:
            nc_y = np.asarray(negative_control_y, dtype=np.float64).ravel()
            nc_binary = set(np.unique(nc_y).tolist()).issubset({0.0, 1.0})
            nc_psi = np.zeros(n, dtype=np.float64)
            for tr_idx, te_idx in skf.split(X_arr, a_arr):
                sc = StandardScaler()
                X_tr_s = sc.fit_transform(X_arr[tr_idx])
                X_te_s = sc.transform(X_arr[te_idx])
                a_tr, ncy_tr = a_arr[tr_idx], nc_y[tr_idx]
                nc1 = self._fit_outcome_model(X_tr_s[a_tr == 1], ncy_tr[a_tr == 1], nc_binary, self.random_state)
                nc0 = self._fit_outcome_model(X_tr_s[a_tr == 0], ncy_tr[a_tr == 0], nc_binary, self.random_state)
                p1 = self._predict_outcome(nc1, X_te_s, nc_binary)
                p0 = self._predict_outcome(nc0, X_te_s, nc_binary)
                e_te = e_clip[te_idx]
                nc_psi[te_idx] = (p1 - p0) + (a_arr[te_idx] / e_te) * (nc_y[te_idx] - p1) - ((1 - a_arr[te_idx]) / (1.0 - e_te)) * (nc_y[te_idx] - p0)
            nc_ate = float(np.mean(nc_psi))
            nc_se = float(np.std(nc_psi, ddof=1) / math.sqrt(max(1, n)))
            nc_null_covered = abs(nc_ate) <= max(1.96 * nc_se, 0.05)
            nc_summary = {
                "negative_control_outcome": self.protocol.negative_control_outcome or "specified_negative_control",
                "nc_ate": round(nc_ate, 5),
                "nc_se": round(nc_se, 5),
                "null_effect_consistent": bool(nc_null_covered),
            }

        # Fit full nuisance + CATE projection on out-of-fold pseudo-outcomes `psi`,
        # AND compute genuine strictly out-of-fold CATE predictions via training folds only.
        oof_cate_preds = np.zeros(n, dtype=np.float64)
        for tr_idx, te_idx in skf.split(X_arr, a_arr):
            sc_c = StandardScaler()
            X_tr_c = sc_c.fit_transform(X_arr[tr_idx])
            X_te_c = sc_c.transform(X_arr[te_idx])
            # Re-compute training-fold-only nuisance pseudo-outcomes via inner folds so test samples never influence psi_tr
            inner_k = min(3, max(2, min(int(np.sum(a_arr[tr_idx] == 1)), int(np.sum(a_arr[tr_idx] == 0))) // 2))
            psi_tr = np.zeros(len(tr_idx), dtype=np.float64)
            in_skf = StratifiedKFold(n_splits=inner_k, shuffle=True, random_state=self.random_state)
            for itr, ite in in_skf.split(X_tr_c, a_arr[tr_idx]):
                a_itr, y_itr = a_arr[tr_idx][itr], y_arr[tr_idx][itr]
                if np.sum(a_itr == 1) < 2 or np.sum(a_itr == 0) < 2:
                    continue
                p_in = LogisticRegression(C=1.0, max_iter=1000, random_state=self.random_state).fit(X_tr_c[itr], a_itr)
                e_ite = np.clip(p_in.predict_proba(X_tr_c[ite])[:, 1], lo, hi)
                m1_in = self._fit_outcome_model(X_tr_c[itr][a_itr == 1], y_itr[a_itr == 1], self._binary_outcome, self.random_state)
                m0_in = self._fit_outcome_model(X_tr_c[itr][a_itr == 0], y_itr[a_itr == 0], self._binary_outcome, self.random_state)
                mu1_ite = self._predict_outcome(m1_in, X_tr_c[ite], self._binary_outcome)
                mu0_ite = self._predict_outcome(m0_in, X_tr_c[ite], self._binary_outcome)
                a_ite, y_ite = a_arr[tr_idx][ite], y_arr[tr_idx][ite]
                psi_tr[ite] = (mu1_ite - mu0_ite) + (a_ite / e_ite) * (y_ite - mu1_ite) - ((1 - a_ite) / (1.0 - e_ite)) * (y_ite - mu0_ite)
            c_fold = Ridge(alpha=25.0, random_state=self.random_state).fit(X_tr_c, psi_tr)
            oof_cate_preds[te_idx] = c_fold.predict(X_te_c)

        self._scaler = StandardScaler().fit(X_arr)
        X_full_s = self._scaler.transform(X_arr)
        self._prop_full = LogisticRegression(C=1.0, max_iter=1000, random_state=self.random_state).fit(X_full_s, a_arr)
        self._mu1_full = self._fit_outcome_model(X_full_s[a_arr == 1], y_arr[a_arr == 1], self._binary_outcome, self.random_state)
        self._mu0_full = self._fit_outcome_model(X_full_s[a_arr == 0], y_arr[a_arr == 0], self._binary_outcome, self.random_state)
        self._cate_ridge = Ridge(alpha=25.0, random_state=self.random_state).fit(X_full_s, psi)

        abstained = not positivity_ok
        status = "IDENTIFIED_AIPW_ESTIMATE" if not abstained else "ABSTAINED_POSITIVITY_VIOLATION"

        self._fitted_summary = {
            "status": status,
            "abstained": abstained,
            "epistemic_class": "MODEL_DERIVED_ESTIMATE",
            "protocol": self.protocol.to_dict(),
            "sample_sizes": {"total": int(n), "treated_A1": n1, "control_A0": n0},
            "prognostic_separation": {
                "mean_marginal_risk_P_Y_given_X": round(float(np.mean(mu_prog_hat)), 4),
                "std_marginal_risk": round(float(np.std(mu_prog_hat)), 4),
                "note": "Prognostic P(Y|X) is strictly separated from causal treatment contrast E[Y(1)-Y(0)|X].",
            },
            "causal_estimand": {
                "ate_aipw": round(ate, 5) if not abstained else None,
                "ate_se": round(se, 5),
                "ate_ci95": ci95 if not abstained else None,
                "adjusted_treated_mean": round(mean_y1_adj, 4),
                "adjusted_control_mean": round(mean_y0_adj, 4),
                "naive_unadjusted_diff": round(float(np.mean(y_arr[a_arr == 1]) - np.mean(y_arr[a_arr == 0])), 5),
            },
            "positivity_and_confounding": {
                "overlap_fraction_in_0.05_0.95": round(overlap_fraction, 4),
                "min_propensity": round(float(np.min(e_hat)), 4),
                "max_propensity": round(float(np.max(e_hat)), 4),
                "positivity_gate_passed": bool(positivity_ok),
                "e_value_point_estimate": round(e_val, 3),
                "negative_control_check": nc_summary,
            },
            "oof_cate_predictions": oof_cate_preds.tolist(),
            "in_sample_cate_fitted": self._cate_ridge.predict(X_full_s).tolist(),
            "oof_prognostic_risk": mu_prog_hat.tolist(),
        }
        return self._fitted_summary

    def predict_patient_contrast(self, x_patient: Sequence[float]) -> Dict[str, Any]:
        if self._scaler is None or self._prop_full is None or self._cate_ridge is None:
            raise RuntimeError("CausalTreatmentEffectEstimator has not been fitted.")
        xp = np.asarray(x_patient, dtype=np.float64).reshape(1, -1)
        xp_s = self._scaler.transform(xp)
        prop = float(self._prop_full.predict_proba(xp_s)[0, 1])
        lo, hi = self.propensity_clip
        in_overlap = (lo <= prop <= hi) and not bool((self._fitted_summary or {}).get("abstained", False))
        mu1 = float(self._predict_outcome(self._mu1_full, xp_s, self._binary_outcome)[0])
        mu0 = float(self._predict_outcome(self._mu0_full, xp_s, self._binary_outcome)[0])
        cate_dr = float(self._cate_ridge.predict(xp_s)[0])
        return {
            "status": "IDENTIFIED_COUNTERFACTUAL_HYPOTHESIS" if in_overlap else "ABSTAINED_OUTSIDE_POSITIVITY_OVERLAP",
            "abstained": not in_overlap,
            "epistemic_class": "MODEL_DERIVED_ESTIMATE",
            "propensity_score": round(prop, 4),
            "expected_outcome_treated": round(mu1, 4),
            "expected_outcome_control": round(mu0, 4),
            "cate_doubly_robust": round(cate_dr, 4) if in_overlap else None,
            "caution": "Model-derived causal treatment-effect hypothesis under TargetTrialProtocol; not an observed patient outcome.",
        }
