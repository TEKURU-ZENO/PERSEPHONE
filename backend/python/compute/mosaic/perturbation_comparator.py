"""
Perturbation Comparators for PERSEPHONE Cellular Response Intelligence:
1. `GDSC2AssayRetrievalBaseline` (formerly `Zo1PerturbationComparator`): exploratory assay-response
   (LN_IC50) retrieval-and-rescale baseline over Sanger GDSC2 MoBEMs + pathway features. Strictly labelled
   as an assay-response baseline, NOT equivalent to single-cell transcriptional Zo-1.
2. `Zo1SingleCellOperator`: faithful closed-form implementation of Section 4 of Brilli & Georgila
   ("Retrieval, not pretraining: Zo-1 sets the state of the art in single-cell perturbation prediction",
    arXiv:2612.04139v1, Dec 2026):
      - Axis C (cross-context kernel K_chem over shared perturbations across other contexts) &
        Axis P (in-context perturbation kernel K_pert over related drugs in the target cell context),
      - Stage 1: per-gene diagonal rescale `d` via ridge penalty `mu = 0.1`,
      - Stage 2: reduced-rank closed-form residual operator
        `W* = (X_c^T X_c + lam * I)^(-1) X_c^T R`, truncated to rank `r`,
      - Reliability score: log1p(kernel evidence mass) enabling calibrated query abstention.
   (Note: `dbrilli/zo1` HuggingFace weights are access-restricted / HTTP 401 gated, so this operator
    implements the published Section 4 closed-form equations directly from the paper.)
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np


class GDSC2AssayRetrievalBaseline:
    """
    Exploratory GDSC2 LN_IC50 assay-response retrieval-and-rescale baseline with similarity abstention.
    Not comparable to single-cell transcriptional Pearson Delta benchmarks.
    """

    def __init__(
        self,
        *,
        top_k: int = 15,
        temperature: float = 0.25,
        tau_abstain: float = 0.35,
    ):
        self.top_k = int(top_k)
        self.temperature = float(temperature)
        self.tau_abstain = float(tau_abstain)

        self._train_features: Optional[np.ndarray] = None
        self._train_y: Optional[np.ndarray] = None
        self._train_drugs: Optional[np.ndarray] = None
        self._train_lines: Optional[np.ndarray] = None
        self._global_mean: float = 0.0
        self._drug_offsets: Dict[str, float] = {}
        self._line_offsets: Dict[int, float] = {}

    @staticmethod
    def _row_normalize(X: np.ndarray) -> np.ndarray:
        norms = np.linalg.norm(X, axis=1, keepdims=True)
        return X / np.maximum(norms, 1e-9)

    def fit(
        self,
        features: np.ndarray,
        y_ic50: np.ndarray,
        drug_names: Sequence[str],
        cosmic_ids: Sequence[int],
    ) -> "GDSC2AssayRetrievalBaseline":
        X_norm = self._row_normalize(np.asarray(features, dtype=np.float64))
        y_arr = np.asarray(y_ic50, dtype=np.float64).ravel()
        d_arr = np.asarray([str(d) for d in drug_names], dtype=object)
        c_arr = np.asarray([int(c) for c in cosmic_ids], dtype=np.int64)

        self._train_features = X_norm
        self._train_y = y_arr
        self._train_drugs = d_arr
        self._train_lines = c_arr
        self._global_mean = float(np.mean(y_arr)) if len(y_arr) > 0 else 0.0

        self._drug_offsets = {
            str(d): float(np.sum(y_arr[d_arr == d] - self._global_mean) / (np.sum(d_arr == d) + 5.0))
            for d in np.unique(d_arr)
        }
        self._line_offsets = {
            int(cid): float(np.sum(y_arr[c_arr == cid] - self._global_mean) / (np.sum(c_arr == cid) + 5.0))
            for cid in np.unique(c_arr)
        }
        return self

    def predict(
        self,
        features: np.ndarray,
        drug_names: Sequence[str],
        cosmic_ids: Sequence[int],
    ) -> Dict[str, Any]:
        if self._train_features is None or self._train_y is None:
            raise RuntimeError("GDSC2AssayRetrievalBaseline must be fitted before prediction.")

        Q = self._row_normalize(np.asarray(features, dtype=np.float64))
        sims = Q @ self._train_features.T

        preds = np.zeros(len(Q), dtype=np.float64)
        max_sims = np.zeros(len(Q), dtype=np.float64)
        abstained = np.zeros(len(Q), dtype=bool)
        k_eff = min(self.top_k, self._train_features.shape[0])

        for i in range(len(Q)):
            s_row = sims[i]
            top_idx = np.argpartition(-s_row, k_eff - 1)[:k_eff] if k_eff < len(s_row) else np.arange(len(s_row))
            top_s = s_row[top_idx]
            max_sim = float(np.max(top_s)) if len(top_s) > 0 else 0.0
            max_sims[i] = max_sim
            abstained[i] = bool(max_sim < self.tau_abstain)

            w = np.exp(np.clip((top_s - max_sim) / max(1e-4, self.temperature), -30.0, 0.0))
            w_sum = float(np.sum(w))
            w = (w / w_sum) if w_sum > 0 else np.full(len(top_idx), 1.0 / max(1, len(top_idx)))

            base_ret = float(np.sum(w * self._train_y[top_idx]))
            d_q = str(drug_names[i])
            c_q = int(cosmic_ids[i])
            d_ret_mean = float(np.sum(w * np.array([self._drug_offsets.get(str(self._train_drugs[j]), 0.0) for j in top_idx])))
            c_ret_mean = float(np.sum(w * np.array([self._line_offsets.get(int(self._train_lines[j]), 0.0) for j in top_idx])))
            preds[i] = base_ret + 0.5 * (self._drug_offsets.get(d_q, d_ret_mean) - d_ret_mean) + 0.5 * (self._line_offsets.get(c_q, c_ret_mean) - c_ret_mean)

        return {
            "predictions": preds,
            "max_similarity": max_sims,
            "abstained": abstained,
            "abstain_rate": round(float(np.mean(abstained)), 4) if len(abstained) else 0.0,
            "epistemic_class": "EXPERIMENTAL_MEASUREMENT",
            "comparator_scope": "GDSC2_ASSAY_RESPONSE_RETRIEVAL_BASELINE_NOT_SINGLE_CELL_ZO1",
        }


# Backward import alias preserved cleanly
Zo1PerturbationComparator = GDSC2AssayRetrievalBaseline


class Zo1SingleCellOperator:
    """
    Closed-form retrieval-and-rescaling operator following Section 4 of Brilli & Georgila
    (arXiv:2612.04139v1, Dec 2026) over single-cell pseudobulk perturbation LFC vectors `delta(c, p)`.

    Given kernel-retrieved analogue vectors `X` (N x G) and measured target responses `Y` (N x G):
      1. Center columns `X_c = X - mean(X)`, `Y_c = Y - mean(Y)`.
      2. Fit per-gene diagonal rescale `d` with ridge penalty `mu` (Eq. 7).
      3. Compute residual `R = Y_c - X_c * d` and closed-form operator
         `W* = (X_c^T X_c + lam * I)^(-1) X_c^T R` (dual form when N < G!), truncated to rank `r` (Eqs. 8-9).
      4. Emit `log1p(kernel_mass)` + top-similarity reliability score for abstention gating.
    """

    def __init__(
        self,
        *,
        mu_diag: float = 0.1,
        lam_operator: Optional[float] = None,
        rank_r: int = 128,
        top_m: int = 16,
        temperature: float = 0.20,
        tau_reliability: float = 0.30,
    ):
        self.mu_diag = float(mu_diag)
        self.lam_operator = None if lam_operator is None else float(lam_operator)
        self.selected_lam_: Optional[float] = self.lam_operator
        self.rank_r = int(rank_r)
        self.top_m = int(top_m)
        self.temperature = float(temperature)
        self.tau_reliability = float(tau_reliability)

        self._train_p_feats: Optional[np.ndarray] = None
        self._train_deltas: Optional[np.ndarray] = None
        self._x_mean: Optional[np.ndarray] = None
        self._y_mean: Optional[np.ndarray] = None
        self._d: Optional[np.ndarray] = None
        self._dual_weights: Optional[np.ndarray] = None
        self._v_r: Optional[np.ndarray] = None
        self._xc: Optional[np.ndarray] = None

    @staticmethod
    def _l2_rows(M: np.ndarray) -> np.ndarray:
        norms = np.linalg.norm(M, axis=1, keepdims=True)
        return M / np.maximum(norms, 1e-9)

    def _retrieve_analogue_matrix(
        self,
        query_p_feats: np.ndarray,
        bank_p_feats: np.ndarray,
        bank_deltas: np.ndarray,
        bank_mask: np.ndarray,
        fallback_mean: np.ndarray,
        *,
        exclude_self: bool = False,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        Q = self._l2_rows(query_p_feats)
        B = self._l2_rows(bank_p_feats)
        sims = Q @ B.T
        if exclude_self and sims.shape[0] == sims.shape[1]:
            np.fill_diagonal(sims, -1e9)

        X_out = np.zeros((len(Q), bank_deltas.shape[1]), dtype=np.float64)
        X_obs_mask = np.zeros((len(Q), bank_deltas.shape[1]), dtype=bool)
        rel_scores = np.zeros(len(Q), dtype=np.float64)
        max_sims = np.zeros(len(Q), dtype=np.float64)
        k_eff = min(self.top_m, max(1, B.shape[0] - (1 if exclude_self else 0)))

        y_safe = np.where(bank_mask, bank_deltas, 0.0)
        m_float = bank_mask.astype(np.float64)

        for i in range(len(Q)):
            s_row = sims[i]
            top_idx = np.argpartition(-s_row, k_eff - 1)[:k_eff] if k_eff < len(s_row) else np.arange(len(s_row))
            top_s = np.maximum(0.0, s_row[top_idx])
            m_sim = float(np.max(top_s)) if len(top_s) else 0.0
            max_sims[i] = m_sim
            w = top_s * np.exp(np.clip((top_s - m_sim) / max(1e-4, self.temperature), -20.0, 0.0))
            mass = float(np.sum(w))
            rel_scores[i] = float(math.log1p(mass) * max(0.0, m_sim))
            w = (w / mass) if mass > 1e-9 else np.full(len(top_idx), 1.0 / len(top_idx))

            # Mask-aware analogue retrieval: renormalize per gene ONLY over observed neighbors
            sub_m = m_float[top_idx]
            w_gene = w[:, None] * sub_m
            w_gene_sum = np.sum(w_gene, axis=0)
            has_obs = w_gene_sum > 1e-12
            row_val = fallback_mean.copy()
            if np.any(has_obs):
                num = np.sum(w[:, None] * y_safe[top_idx], axis=0)
                row_val[has_obs] = num[has_obs] / w_gene_sum[has_obs]
            X_out[i] = row_val
            X_obs_mask[i] = has_obs
        return X_out, rel_scores, max_sims

    def fit(
        self,
        pert_features: np.ndarray,
        deltas_lfc: np.ndarray,
        observed_mask: Optional[np.ndarray] = None,
    ) -> "Zo1SingleCellOperator":
        P = np.asarray(pert_features, dtype=np.float64)
        Y_raw = np.asarray(deltas_lfc, dtype=np.float64)
        M = np.isfinite(Y_raw) if observed_mask is None else (np.asarray(observed_mask, dtype=bool) & np.isfinite(Y_raw))
        self._train_p_feats = P
        self._train_deltas = Y_raw
        self._train_mask = M

        obs_counts = np.sum(M, axis=0)
        y_mean = np.zeros(Y_raw.shape[1], dtype=np.float64)
        has_y = obs_counts > 0
        y_safe = np.where(M, Y_raw, 0.0)
        y_mean[has_y] = np.sum(y_safe[:, has_y], axis=0) / obs_counts[has_y]
        self._y_mean = y_mean

        X, _, _ = self._retrieve_analogue_matrix(P, P, Y_raw, M, y_mean, exclude_self=True)
        self._x_mean = np.mean(X, axis=0)
        Xc = X - self._x_mean
        Yc = np.where(M, y_safe - self._y_mean, 0.0)
        self._xc = Xc

        # Observed-row-only per-gene diagonal rescale (never treats unobserved entries as zero)
        denom = np.sum(np.where(M, Xc * Xc, 0.0), axis=0) + self.mu_diag
        self._d = np.sum(np.where(M, Xc * Yc, 0.0), axis=0) / np.maximum(denom, 1e-9)
        R = np.where(M, Yc - Xc * self._d, 0.0)

        n_train = Xc.shape[0]
        K = Xc @ Xc.T
        if self.lam_operator is not None:
            lam_use = self.lam_operator
        else:
            evals, evecs = np.linalg.eigh(K)
            evals = np.maximum(evals, 0.0)
            Rt = evecs.T @ R
            mean_k = max(1.0, float(np.trace(K)) / max(1, n_train))
            candidates = [mean_k * m for m in (0.1, 0.5, 2.0, 10.0, 50.0)]
            best_gcv = float("inf")
            lam_use = candidates[2]
            for lam_c in candidates:
                shrink = lam_c / (evals + lam_c)
                loo_res = (evecs * shrink[None, :]) @ Rt
                denom_df = max(1e-6, float(np.mean(shrink)))
                gcv = float(np.mean((loo_res / denom_df) ** 2))
                if gcv < best_gcv:
                    best_gcv = gcv
                    lam_use = float(lam_c)
        self.selected_lam_ = lam_use
        gram = K + lam_use * np.eye(n_train, dtype=np.float64)
        alpha = np.linalg.solve(gram, R)
        XW = K @ alpha

        r_eff = min(self.rank_r, max(1, min(XW.shape) - 1))
        _, _, vt = np.linalg.svd(XW, full_matrices=False)
        V_r = vt[:r_eff, :]
        self._v_r = V_r
        self._dual_weights = alpha @ V_r.T
        return self

    def predict(self, query_pert_features: np.ndarray) -> Dict[str, Any]:
        if self._train_p_feats is None or self._train_deltas is None or self._dual_weights is None or self._v_r is None:
            raise RuntimeError("Zo1SingleCellOperator must be fitted before prediction.")
        Q_p = np.asarray(query_pert_features, dtype=np.float64)
        X_q, rel_scores, max_sims = self._retrieve_analogue_matrix(
            Q_p, self._train_p_feats, self._train_deltas, self._train_mask, self._y_mean, exclude_self=False
        )
        Xc_q = X_q - self._x_mean
        cross = (Xc_q @ self._xc.T) @ self._dual_weights
        pred_delta = self._y_mean + Xc_q * self._d + (cross @ self._v_r)
        abstained = rel_scores < self.tau_reliability
        return {
            "predicted_delta": pred_delta,
            "reliability_scores": rel_scores,
            "max_similarity": max_sims,
            "abstained": abstained,
            "abstain_rate": round(float(np.mean(abstained)), 4) if len(abstained) else 0.0,
        }
