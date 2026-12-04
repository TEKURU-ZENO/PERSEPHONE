"""
PERSEPHONE Mutational Signature Classifier & Genomic Instability Analyzer.

Performs signature deconvolution using Non-Negative Least Squares (NNLS) against
the complete COSMIC v3.4 SBS reference catalog (96 trinucleotide contexts x 86 signatures),
augmented with reconstruction error diagnostics and multinomial bootstrap exposure
uncertainty intervals. Also computes FDA-aligned TMB and Bethesda consensus MSI.
"""
from __future__ import annotations

import csv
import os
from typing import Any, Dict, List
import numpy as np
from scipy.optimize import nnls


class MutationSignatureClassifier:
    """
    Deconvolutes somatic mutational signatures against COSMIC v3.4 SBS96 with
    multinomial bootstrap stability and reconstruction diagnostics.
    """

    _REFERENCE_PATH = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "../../../../datasets/reference/cosmic_sbs96_reference.csv")
    )
    _CONTEXTS = None
    _SIGNATURE_NAMES = None
    _REFERENCE_MATRIX = None

    @classmethod
    def _load_reference(cls):
        if cls._REFERENCE_MATRIX is not None:
            return cls._CONTEXTS, cls._SIGNATURE_NAMES, cls._REFERENCE_MATRIX

        if not os.path.exists(cls._REFERENCE_PATH):
            raise FileNotFoundError(f"COSMIC SBS96 reference file missing at {cls._REFERENCE_PATH}")

        contexts = []
        matrix = []
        with open(cls._REFERENCE_PATH, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            header = next(reader)
            sig_names = header[1:]
            for row in reader:
                if row:
                    contexts.append(row[0])
                    matrix.append([float(x) for x in row[1:]])

        cls._CONTEXTS = contexts
        cls._SIGNATURE_NAMES = sig_names
        cls._REFERENCE_MATRIX = np.array(matrix, dtype=float)  # Shape (96, 86)
        return cls._CONTEXTS, cls._SIGNATURE_NAMES, cls._REFERENCE_MATRIX

    @classmethod
    def classify_signature(cls, counts_96, n_bootstrap: int = 30, seed: int = 42) -> Dict[str, Any]:
        """
        Deconvolutes a 96-channel trinucleotide count vector into COSMIC v3.4 SBS exposures,
        reporting reconstruction diagnostics (`cosine_similarity`, `l2_reconstruction_error`,
        `unexplained_variance_fraction`) and parametric multinomial bootstrap 95% intervals.
        """
        if isinstance(counts_96, dict):
            counts = counts_96.get("counts_96") or counts_96.get("trinucleotide_counts")
        else:
            counts = counts_96

        if counts is None or len(counts) != 96:
            raise ValueError("Input must be a 96-channel trinucleotide context count vector")

        x = np.asarray(counts, dtype=float)
        if np.any(x < 0):
            raise ValueError("Trinucleotide mutation counts must be non-negative.")

        total_mutations = int(round(float(np.sum(x))))
        warning = None
        if total_mutations < 50:
            warning = "Warning: Total mutation count (< 50) is statistically underpowered for reliable deconvolution"

        _, sig_names, A = cls._load_reference()

        weights, l2_residual = nnls(A, x)
        reconstructed = A @ weights

        norm_x = float(np.linalg.norm(x))
        norm_r = float(np.linalg.norm(reconstructed))
        cosine_sim = float(np.dot(x, reconstructed) / (norm_x * norm_r)) if (norm_x > 0 and norm_r > 0) else 0.0
        rel_l2_error = float(l2_residual / norm_x) if norm_x > 0 else 0.0
        total_var = float(np.sum((x - np.mean(x)) ** 2))
        unexplained_var = float(np.sum((x - reconstructed) ** 2) / total_var) if total_var > 0 else 0.0

        # Multinomial bootstrap uncertainty estimation across observed substitutions
        boot_fracs = None
        if total_mutations > 0 and n_bootstrap >= 5:
            probs = x / np.sum(x)
            rng = np.random.default_rng(seed)
            samples = rng.multinomial(total_mutations, probs, size=int(n_bootstrap)).astype(float)
            boot_matrix = np.zeros((int(n_bootstrap), A.shape[1]), dtype=float)
            for b_idx in range(int(n_bootstrap)):
                bw, _ = nnls(A, samples[b_idx])
                bsum = float(np.sum(bw))
                if bsum > 0:
                    boot_matrix[b_idx] = bw / bsum
            boot_fracs = boot_matrix

        sum_w = float(np.sum(weights))
        exposures: List[Dict[str, Any]] = []
        if sum_w > 0:
            for idx, w in enumerate(weights):
                if w > 1e-4:
                    frac = float(w / sum_w)
                    ci_low, ci_high, stability = None, None, None
                    if boot_fracs is not None:
                        col = boot_fracs[:, idx]
                        ci_low = round(float(np.percentile(col, 2.5)), 4)
                        ci_high = round(float(np.percentile(col, 97.5)), 4)
                        stability = round(float(np.mean(col >= 0.01)), 4)
                    exposures.append({
                        "signature": sig_names[idx],
                        "weight": round(float(w), 4),
                        "fraction": round(frac, 4),
                        "ci_95_fraction": [ci_low, ci_high] if ci_low is not None else None,
                        "bootstrap_selection_stability": stability,
                    })
            exposures.sort(key=lambda item: item["weight"], reverse=True)

        if exposures:
            dominant_sig = exposures[0]["signature"]
            dominant_weight = exposures[0]["weight"]
        else:
            dominant_sig = "SBS1"
            dominant_weight = 0.0

        hrd_sbs3_frac = next((e["fraction"] for e in exposures if e["signature"] == "SBS3"), 0.0)

        return {
            "dominant_signature": dominant_sig,
            "dominant_weight": dominant_weight,
            "confidence": round(cosine_sim, 4),
            "cosine_similarity": round(cosine_sim, 4),
            "reconstruction_diagnostics": {
                "cosine_similarity": round(cosine_sim, 4),
                "l2_reconstruction_error": round(float(l2_residual), 4),
                "relative_l2_error": round(rel_l2_error, 4),
                "unexplained_variance_fraction": round(min(1.0, unexplained_var), 4),
                "bootstrap_replicates": int(n_bootstrap) if boot_fracs is not None else 0,
            },
            "hrd_sbs3_fraction": round(hrd_sbs3_frac, 4),
            "exposures": exposures,
            "contributing_signatures": exposures,
            "total_mutations": total_mutations,
            "warning": warning,
        }

    @classmethod
    def generate_synthetic_counts(cls, genes: list, total_mutations: int = 150) -> list:
        """
        UNIT-TEST VECTOR HELPER ONLY (never invoked by `GenomicsRegistry` or production routes).
        Constructs a deterministic 96-channel test vector from COSMIC reference columns
        strictly to verify NNLS solver recovery in unit tests.
        """
        _, sig_names, A = cls._load_reference()
        gene_set = {str(g).upper() for g in genes}
        if gene_set.intersection({"BRCA1", "BRCA2", "RAD51", "PALB2"}):
            profile = 0.70 * A[:, sig_names.index("SBS3")] + 0.15 * A[:, sig_names.index("SBS1")] + 0.15 * A[:, sig_names.index("SBS5")]
        elif gene_set.intersection({"MLH1", "MSH2", "MSH6", "PMS2"}):
            profile = 0.80 * A[:, sig_names.index("SBS6")] + 0.20 * A[:, sig_names.index("SBS1")]
        else:
            profile = 0.40 * A[:, sig_names.index("SBS1")] + 0.60 * A[:, sig_names.index("SBS5")]

        profile = profile / np.sum(profile)
        return np.round(profile * total_mutations).astype(int).tolist()

    @staticmethod
    def compute_tmb(variant_count: int, exome_size_mb: float = 30.0) -> dict:
        if exome_size_mb <= 0:
            raise ValueError("exome_size_mb must be positive.")
        tmb_score = variant_count / exome_size_mb
        status = "TMB-High" if tmb_score >= 10.0 else "TMB-Low"
        return {
            "tmb_score": round(tmb_score, 2),
            "tmb_status": status,
            "threshold": 10.0,
            "exome_size_mb": exome_size_mb,
            "guideline": "FDA pembrolizumab tissue-agnostic cutoff (KEYNOTE-158)",
        }

    @staticmethod
    def compute_msi_score(microsatellite_loci: list) -> dict:
        if not microsatellite_loci:
            return {
                "msi_score": 0.0,
                "msi_status": "MSS",
                "unstable_loci_count": 0,
                "total_loci": 0,
            }
        total_loci = len(microsatellite_loci)
        unstable_count = sum(1 for locus in microsatellite_loci if not locus.get("stable", True))
        msi_score = unstable_count / total_loci
        if total_loci == 5:
            status = "MSI-H" if unstable_count >= 2 else ("MSI-L" if unstable_count == 1 else "MSS")
        else:
            status = "MSI-H" if msi_score >= 0.30 else "MSS"
        return {
            "msi_score": round(msi_score, 3),
            "msi_status": status,
            "unstable_loci_count": unstable_count,
            "total_loci": total_loci,
            "criteria": "Bethesda consensus (Boland et al., 1998)",
        }
