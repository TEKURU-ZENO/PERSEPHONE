"""
Counterfactual Scenario Comparator (Sandbox Only).

Computes exact Mantel-Haenszel log-rank test statistics and Peto-Peto / score
hazard ratios across simulated ODE parameter ensembles, replacing the legacy
median-ratio heuristic. All outputs carry explicit sandbox simulation disclaimers
and are excluded from clinical decision support and real-world benchmarks.
"""
import math
from scipy.stats import chi2 as scipy_chi2
from backend.python.compute.counterfactual.uncertainty import CounterfactualUncertaintyEngine
from backend.python.compute.counterfactual.provenance import ScenarioProvenanceEngine
from backend.python.compute.counterfactual.treatment_matrix import TreatmentMatrix


def _mantel_haenszel_logrank_and_peto_hr(control_sims, arm_sims):
    """
    Computes exact two-sample Mantel-Haenszel log-rank statistic and Peto one-step
    hazard ratio from right-censored progression times.
    """
    ctrl_t = [float(r.get("ttp", r.get("ttp_days", r.get("time_to_progression", 0.0)))) for r in control_sims]
    ctrl_e = [1 if r.get("progressed") else 0 for r in control_sims]
    arm_t = [float(r.get("ttp", r.get("ttp_days", r.get("time_to_progression", 0.0)))) for r in arm_sims]
    arm_e = [1 if r.get("progressed") else 0 for r in arm_sims]

    total_events = sum(ctrl_e) + sum(arm_e)
    if total_events == 0:
        return "ZERO_EVENTS", "ZERO_EVENTS"

    event_times = sorted({t for t, e in zip(ctrl_t + arm_t, ctrl_e + arm_e) if e == 1})
    if not event_times:
        return "ZERO_EVENTS", "ZERO_EVENTS"

    obs_minus_exp = 0.0
    var_sum = 0.0
    for t in event_times:
        n0 = sum(1 for x in ctrl_t if x >= t)
        n1 = sum(1 for x in arm_t if x >= t)
        n = n0 + n1
        if n <= 1 or n0 == 0 or n1 == 0:
            continue
        d0 = sum(1 for x, e in zip(ctrl_t, ctrl_e) if x == t and e == 1)
        d1 = sum(1 for x, e in zip(arm_t, arm_e) if x == t and e == 1)
        d = d0 + d1
        e1 = d * (n1 / n)
        v1 = (n0 * n1 * d * (n - d)) / (n * n * (n - 1))
        obs_minus_exp += (d1 - e1)
        var_sum += v1

    if var_sum <= 1e-12:
        return None, None

    chi2_stat = (obs_minus_exp ** 2) / var_sum
    p_val = float(scipy_chi2.sf(chi2_stat, df=1))

    # Peto log-HR estimator: (O_arm - E_arm) / V, SE = 1 / sqrt(V)
    ln_hr = obs_minus_exp / var_sum
    se_ln_hr = 1.0 / math.sqrt(var_sum)
    # Clamp extreme Peto step when one arm has 0 events
    ln_hr_clamped = max(-4.0, min(4.0, ln_hr))
    hr_est = math.exp(ln_hr_clamped)
    hr_low = math.exp(max(-6.0, ln_hr_clamped - 1.959964 * se_ln_hr))
    hr_high = math.exp(min(6.0, ln_hr_clamped + 1.959964 * se_ln_hr))

    hr_block = {
        "value": round(hr_est, 3),
        "method": "Peto-Peto score estimator (sandbox ensemble only)",
        "interpretation": "Lower simulated hazard" if hr_high < 1.0 else ("Higher simulated hazard" if hr_low > 1.0 else "Indeterminate"),
        "uncertainty": {
            "lower_bound": round(hr_low, 3),
            "upper_bound": round(hr_high, 3),
            "ci_level": 0.95,
        },
    }
    lr_block = {
        "chi_square": round(chi2_stat, 4),
        "p_value": round(p_val, 6),
        "method": "Mantel-Haenszel 1-df log-rank test (sandbox ensemble only)",
        "statistically_significant": bool(p_val < 0.05),
    }
    return hr_block, lr_block


class CounterfactualComparator:
    """
    Compares multi-arm ODE sensitivity scenarios against a control regimen.
    """

    @classmethod
    def compare_arms(cls, simulation_output, outcomes_by_arm, control_arm="mtd", anchor_patient_id=None):
        raw_results = simulation_output.get("arm_results", {})
        if control_arm not in raw_results:
            control_arm = list(raw_results.keys())[0] if raw_results else "mtd"

        control_sims = raw_results.get(control_arm, [])
        comparisons = {}
        arm_scores = []

        for arm_id, arm_sims in raw_results.items():
            if arm_id == control_arm:
                continue

            hr_block, log_rank_block = _mantel_haenszel_logrank_and_peto_hr(control_sims, arm_sims)
            if hr_block == "ZERO_EVENTS" or hr_block is None:
                status_msg = "not estimable (0 progression events)" if hr_block == "ZERO_EVENTS" else "not estimable (insufficient risk-set overlap)"
                hr_block = {
                    "value": None,
                    "interpretation": status_msg,
                    "uncertainty": {
                        "lower_bound": None,
                        "upper_bound": None,
                        "ci_level": 0.95,
                        "status": status_msg,
                    },
                    "status": status_msg,
                }
                log_rank_block = {
                    "chi_square": 0.0,
                    "p_value": None,
                    "statistically_significant": False,
                    "status": status_msg,
                }

            uncertainty_block = CounterfactualUncertaintyEngine.estimate_comparison_uncertainty(
                control_sims, arm_sims, ci_level=0.95
            )

            ate_val = uncertainty_block.get("ate_ttp_days", {}).get("value", 0.0) or 0.0
            dose_red = uncertainty_block.get("dose_reduction_percent", {}).get("value", 0.0) or 0.0
            delta_tox = uncertainty_block.get("delta_toxicity", {}).get("value", 0.0) or 0.0

            utility_score = round((ate_val / 60.0) * 0.45 + (dose_red / 100.0) * 0.30 - (delta_tox / 20.0) * 0.25, 3)

            comparisons[arm_id] = {
                "intervention_arm": arm_id,
                "control_arm": control_arm,
                "epistemic_class": "SANDBOX_SIMULATION_HYPOTHESIS",
                "hazard_ratio": hr_block,
                "log_rank_test": log_rank_block,
                "delta_ttp": uncertainty_block.get("ate_ttp_days"),
                "delta_toxicity": uncertainty_block.get("delta_toxicity"),
                "dose_reduction_percent": uncertainty_block.get("dose_reduction_percent"),
                "therapeutic_efficiency_index": uncertainty_block.get("therapeutic_efficiency_index"),
                "resistance_emergence_delta_days": uncertainty_block.get("resistance_emergence_delta_days"),
                "simulated_utility_score": utility_score,
                "scenario_manifest": ScenarioProvenanceEngine.generate_scenario_manifest(control_arm, arm_id, "delta_TTP"),
            }
            arm_scores.append((arm_id, utility_score))

        arm_scores.sort(key=lambda x: x[1], reverse=True)
        best_arm = arm_scores[0][0] if arm_scores else control_arm
        best_score = arm_scores[0][1] if arm_scores else 0.0
        regimen_info = TreatmentMatrix.get_regimen(best_arm) or {}
        ranked = [
            {
                "rank": idx + 1,
                "arm_id": aid,
                "arm_name": (TreatmentMatrix.get_regimen(aid) or {}).get("name", aid),
                "simulated_utility_score": sc,
            }
            for idx, (aid, sc) in enumerate(arm_scores)
        ]

        return {
            "control_arm": control_arm,
            "comparisons": comparisons,
            "ranked_arms": ranked,
            "best_performing_simulated_strategy": {
                "arm_id": best_arm,
                "arm_name": regimen_info.get("name", best_arm),
                "simulated_utility_score": best_score,
                "epistemic_class": "SANDBOX_SIMULATION_HYPOTHESIS",
                "rationale": f"Ranked by multi-objective simulated utility combining Delta TTP, dose reduction, and Delta toxicity against {control_arm}.",
                "qualification": "Simulated ODE sensitivity result under uncalibrated Lotka-Volterra assumptions; not a clinical recommendation.",
            },
            "epistemic_class": "SANDBOX_SIMULATION_HYPOTHESIS",
            "counts_as_clinical_evidence": False,
            "disclaimer": (
                "FOR RESEARCH USE ONLY — SANDBOX SIMULATION ONLY: Results reflect coupled Lotka-Volterra ODE parameter perturbations "
                "under uncalibrated carrying-capacity and competition assumptions. Retired from clinical "
                "research claims; does not estimate causal treatment effects in human patients."
            ),
        }
