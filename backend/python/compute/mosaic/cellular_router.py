"""
Evidence-Aware Adaptive Cellular-Response Router (PERSEPHONE Workstreams C & D).

Combines out-of-fold predictions from:
  1. Foundation model: `google/cellgemma-e4b` (`tahoe` ExpressionDecoder)
  2. Retrieval-and-rescale operator: `Zo1SingleCellOperator`
  3. Linear / Ridge chemical+MoA baseline

via context-adaptive softmax weights learned strictly through nested out-of-fold cross-fitting:
  Delta_hat = w_C(x, p) * Delta_CellGemma + w_Z(x, p) * Delta_Zo1 + w_L(x, p) * Delta_Linear

Strictly bounded to `EXPERIMENTAL_CANCER_MODEL` (never promoted directly to human patient
treatment recommendations without biological-graph & human-cohort validation).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import minimize
from sklearn.model_selection import GroupKFold, KFold
from sklearn.preprocessing import StandardScaler


class AdaptiveCellularResponseRouter:
    """
    Context-aware reliability router over {CellGemma-E4B, Zo-1, Linear} perturbation shifts.
    """

    def __init__(
        self,
        *,
        l2_reg: float = 2.0,
        tau_abstain: float = 0.25,
        n_oof_folds: int = 5,
    ):
        self.l2_reg = float(l2_reg)
        self.tau_abstain = float(tau_abstain)
        self.n_oof_folds = int(n_oof_folds)

        self._scaler: Optional[StandardScaler] = None
        self._W_logits: Optional[np.ndarray] = None  # [F, 3]
        self._b_logits: Optional[np.ndarray] = None  # [3]

    @staticmethod
    def build_context_features(
        delta_cg: np.ndarray,
        delta_zo1: np.ndarray,
        delta_lin: np.ndarray,
        zo1_reliability: Sequence[float],
        dose_um: Sequence[float],
        target_known_flags: Sequence[float],
    ) -> np.ndarray:
        """
        Builds leakage-free context reliability features [N, 6]:
          0: Zo-1 kernel reliability score
          1: log10(dose + 1e-3)
          2: Drug target/MoA annotation known flag (0/1)
          3: Cosine agreement(CellGemma, Zo-1)
          4: Cosine agreement(Zo-1, Linear)
          5: Norm ratio log1p(||CellGemma|| / (||Zo-1|| + 1e-4))
        """
        n = len(delta_zo1)
        feats = np.zeros((n, 6), dtype=np.float64)
        for i in range(n):
            vc = delta_cg[i]
            vz = delta_zo1[i]
            vl = delta_lin[i]
            nc = float(np.linalg.norm(vc))
            nz = float(np.linalg.norm(vz))
            nl = float(np.linalg.norm(vl))

            cos_cz = float(np.dot(vc, vz) / max(1e-9, nc * nz)) if (nc > 0 and nz > 0) else 0.0
            cos_zl = float(np.dot(vz, vl) / max(1e-9, nz * nl)) if (nz > 0 and nl > 0) else 0.0
            feats[i, 0] = float(zo1_reliability[i])
            feats[i, 1] = float(math.log10(max(1e-3, float(dose_um[i]))))
            feats[i, 2] = float(target_known_flags[i])
            feats[i, 3] = cos_cz
            feats[i, 4] = cos_zl
            feats[i, 5] = float(math.log1p(nc / max(1e-4, nz)))
        return feats

    @staticmethod
    def _softmax(logits: np.ndarray) -> np.ndarray:
        z = logits - np.max(logits, axis=1, keepdims=True)
        e = np.exp(np.clip(z, -20.0, 20.0))
        return e / np.sum(e, axis=1, keepdims=True)

    def _fit_logits(
        self,
        X_ctx_s: np.ndarray,
        preds_stack: np.ndarray,  # [N, 3, G]
        y_true: np.ndarray,       # [N, G]
        observed_mask: Optional[np.ndarray] = None,
    ) -> Tuple[np.ndarray, np.ndarray]:
        n, m, g = preds_stack.shape
        f = X_ctx_s.shape[1]
        mask = np.isfinite(y_true) if observed_mask is None else (np.asarray(observed_mask, dtype=bool) & np.isfinite(y_true))
        y_safe = np.where(mask, y_true, 0.0)
        mask_f = mask.astype(np.float64)
        denom = float(max(1.0, np.sum(mask_f)))

        def _loss_and_grad(params: np.ndarray) -> Tuple[float, np.ndarray]:
            W = params[: f * m].reshape(f, m)
            b = params[f * m :]
            logits = X_ctx_s @ W + b
            weights = self._softmax(logits)  # [N, 3]
            y_hat = np.einsum("nm,nmg->ng", weights, preds_stack)
            diff = (y_hat - y_safe) * mask_f
            mse = float(np.sum(diff ** 2) / denom)
            reg = self.l2_reg * float(np.sum(W ** 2))
            loss = mse + reg

            d_yhat = (2.0 / denom) * diff
            d_w = np.einsum("ng,nmg->nm", d_yhat, preds_stack)
            dot = np.sum(d_w * weights, axis=1, keepdims=True)
            d_logits = weights * (d_w - dot)
            gW = X_ctx_s.T @ d_logits + 2.0 * self.l2_reg * W
            gb = np.sum(d_logits, axis=0)
            return loss, np.concatenate([gW.ravel(), gb])

        x0 = np.zeros(f * m + m, dtype=np.float64)
        res = minimize(_loss_and_grad, x0, jac=True, method="L-BFGS-B", options={"maxiter": 150})
        W_opt = res.x[: f * m].reshape(f, m)
        b_opt = res.x[f * m :]
        return W_opt, b_opt

    def fit(
        self,
        delta_cg: np.ndarray,
        delta_zo1: np.ndarray,
        delta_lin: np.ndarray,
        y_true: np.ndarray,
        zo1_reliability: Sequence[float],
        dose_um: Sequence[float],
        target_known_flags: Sequence[float],
        *,
        observed_mask: Optional[np.ndarray] = None,
    ) -> "AdaptiveCellularResponseRouter":
        """Fits and freezes router parameters strictly on an independent development set."""
        X_ctx = self.build_context_features(
            delta_cg, delta_zo1, delta_lin, zo1_reliability, dose_um, target_known_flags
        )
        preds_stack = np.stack([delta_cg, delta_zo1, delta_lin], axis=1)
        self._scaler = StandardScaler().fit(X_ctx)
        self._W_logits, self._b_logits = self._fit_logits(
            self._scaler.transform(X_ctx), preds_stack, y_true, observed_mask=observed_mask
        )
        return self

    def predict(
        self,
        delta_cg: np.ndarray,
        delta_zo1: np.ndarray,
        delta_lin: np.ndarray,
        zo1_reliability: Sequence[float],
        dose_um: Sequence[float],
        target_known_flags: Sequence[float],
    ) -> Dict[str, Any]:
        """Applies frozen router weights to unseen conditions without touching test labels."""
        if self._scaler is None or self._W_logits is None or self._b_logits is None:
            raise RuntimeError("AdaptiveCellularResponseRouter must be fitted before predict().")
        X_ctx = self.build_context_features(
            delta_cg, delta_zo1, delta_lin, zo1_reliability, dose_um, target_known_flags
        )
        preds_stack = np.stack([delta_cg, delta_zo1, delta_lin], axis=1)
        weights = self._softmax(self._scaler.transform(X_ctx) @ self._W_logits + self._b_logits)
        preds = np.einsum("nm,nmg->ng", weights, preds_stack)
        reliability_index = np.maximum(
            np.asarray(zo1_reliability, dtype=np.float64),
            0.5 * (X_ctx[:, 3] + np.asarray(target_known_flags, dtype=np.float64) * 0.4),
        )
        abstained = reliability_index < self.tau_abstain
        return {
            "predictions": preds,
            "weights": weights,
            "mean_weights": {
                "CellGemma-E4B": round(float(np.mean(weights[:, 0])), 4),
                "Zo-1-Operator": round(float(np.mean(weights[:, 1])), 4),
                "Linear-Ridge": round(float(np.mean(weights[:, 2])), 4),
            },
            "reliability_index": reliability_index,
            "abstained": abstained,
            "abstain_rate": round(float(np.mean(abstained)), 4) if len(abstained) else 0.0,
            "epistemic_class": "EXPERIMENTAL_CANCER_MODEL",
            "clinical_translation_allowed": False,
        }

    def cross_fit_and_predict(
        self,
        delta_cg: np.ndarray,
        delta_zo1: np.ndarray,
        delta_lin: np.ndarray,
        y_true: np.ndarray,
        zo1_reliability: Sequence[float],
        dose_um: Sequence[float],
        target_known_flags: Sequence[float],
        *,
        groups: Optional[Sequence[str]] = None,
        observed_mask: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        """
        Grouped out-of-fold router cross-fitting: when `groups` (e.g. drug names or MoAs)
        is supplied, GroupKFold keeps every dose/replicate of the same group together.
        """
        X_ctx = self.build_context_features(
            delta_cg, delta_zo1, delta_lin, zo1_reliability, dose_um, target_known_flags
        )
        preds_stack = np.stack([delta_cg, delta_zo1, delta_lin], axis=1)
        n, _, g = preds_stack.shape
        mask = np.isfinite(y_true) if observed_mask is None else (np.asarray(observed_mask, dtype=bool) & np.isfinite(y_true))

        if groups is not None:
            g_arr = np.asarray([str(x) for x in groups])
            k_eff = min(self.n_oof_folds, max(2, len(set(g_arr))))
            splits = list(GroupKFold(n_splits=k_eff).split(X_ctx, groups=g_arr))
        else:
            k_eff = min(self.n_oof_folds, max(2, n // 4))
            splits = list(KFold(n_splits=k_eff, shuffle=True, random_state=42).split(X_ctx))

        oof_pred = np.zeros((n, g), dtype=np.float64)
        oof_weights = np.zeros((n, 3), dtype=np.float64)

        for tr_idx, te_idx in splits:
            sc = StandardScaler().fit(X_ctx[tr_idx])
            W_f, b_f = self._fit_logits(
                sc.transform(X_ctx[tr_idx]), preds_stack[tr_idx], y_true[tr_idx], observed_mask=mask[tr_idx]
            )
            w_te = self._softmax(sc.transform(X_ctx[te_idx]) @ W_f + b_f)
            oof_weights[te_idx] = w_te
            oof_pred[te_idx] = np.einsum("nm,nmg->ng", w_te, preds_stack[te_idx])

        self._scaler = StandardScaler().fit(X_ctx)
        self._W_logits, self._b_logits = self._fit_logits(
            self._scaler.transform(X_ctx), preds_stack, y_true, observed_mask=mask
        )

        reliability_index = np.maximum(
            np.asarray(zo1_reliability, dtype=np.float64),
            0.5 * (X_ctx[:, 3] + np.asarray(target_known_flags, dtype=np.float64) * 0.4),
        )
        abstained = reliability_index < self.tau_abstain

        return {
            "oof_predictions": oof_pred,
            "oof_weights": oof_weights,
            "mean_weights": {
                "CellGemma-E4B": round(float(np.mean(oof_weights[:, 0])), 4),
                "Zo-1-Operator": round(float(np.mean(oof_weights[:, 1])), 4),
                "Linear-Ridge": round(float(np.mean(oof_weights[:, 2])), 4),
            },
            "reliability_index": reliability_index,
            "abstained": abstained,
            "abstain_rate": round(float(np.mean(abstained)), 4) if len(abstained) else 0.0,
            "epistemic_class": "EXPERIMENTAL_CANCER_MODEL",
            "clinical_translation_allowed": False,
        }
