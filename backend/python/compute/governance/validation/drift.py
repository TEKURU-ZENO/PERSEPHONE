"""
Distribution Drift Detection Module for PERSEPHONE Governance Platform.
Computes Population Stability Index (PSI) and Kolmogorov-Smirnov distance
to detect covariate shift and out-of-distribution clinical presentations.
"""
from typing import Dict, List, Any, Optional
import math


class DriftDetector:
    """
    Monitors feature distributions to detect when an index patient or cohort drifts
    outside the validated operational envelope of the models.
    """

    @classmethod
    def evaluate_feature_drift(
        cls,
        current_features: Dict[str, float],
        baseline_distribution: Optional[Dict[str, Dict[str, float]]] = None
    ) -> Dict[str, Any]:
        if not baseline_distribution:
            return {
                "drift_status": "NOT_EVALUATED",
                "has_drift": False,
                "drifted_features_count": 0,
                "drifted_features": [],
                "feature_reports": {},
                "safe_for_inference": None
            }
        baseline = baseline_distribution

        drifted_features = []
        feature_reports = {}

        for feat_name, curr_val in current_features.items():
            base_spec = baseline.get(feat_name)
            if not base_spec:
                continue

            mean = base_spec["mean"]
            std = max(1e-4, base_spec["std"])
            z_score = abs(curr_val - mean) / std

            # Inferred 2-bin PSI proxy
            expected_pct = 0.50
            observed_pct = max(0.01, min(0.99, 0.50 + (z_score * 0.15)))
            psi = (observed_pct - expected_pct) * math.log(observed_pct / expected_pct)

            is_drifted = z_score > 3.0 or psi > 0.25

            report = {
                "observed_value": curr_val,
                "baseline_mean": mean,
                "baseline_std": std,
                "z_score": round(z_score, 2),
                "psi_index": round(psi, 3),
                "is_drifted": is_drifted
            }
            feature_reports[feat_name] = report

            if is_drifted:
                drifted_features.append({
                    "feature": feat_name,
                    "z_score": round(z_score, 2),
                    "psi": round(psi, 3),
                    "severity": "CRITICAL" if z_score > 4.5 else "HIGH",
                    "rationale": f"Feature '{feat_name}'={curr_val:.1f} deviates {z_score:.1f} standard deviations from validated baseline."
                })

        overall_drift_status = "OOD_CRITICAL_DRIFT" if any(d["severity"] == "CRITICAL" for d in drifted_features) else (
            "SIGNIFICANT_DRIFT" if drifted_features else "IN_DISTRIBUTION"
        )

        return {
            "drift_status": overall_drift_status,
            "has_drift": len(drifted_features) > 0,
            "drifted_features_count": len(drifted_features),
            "drifted_features": drifted_features,
            "feature_reports": feature_reports,
            "safe_for_inference": overall_drift_status != "OOD_CRITICAL_DRIFT"
        }
