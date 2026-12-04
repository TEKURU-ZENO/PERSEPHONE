"""
Parameterized Sensitivity Ensemble Generator for PERSEPHONE Scenario Explorer (Sandbox Only).

NOTE ON DATA POLICY:
Synthetic cohort generation is retired from the clinical and research evaluation pipeline.
This module generates in-silico parameter-perturbation ensembles strictly for exploring
ODE sensitivity in the Regimen Scenario Sandbox (`SANDBOX_SIMULATION_HYPOTHESIS`).
It never invents patient mutations, HRD scores, TMB, or histopathology measurements:
unmeasured patient fields remain explicitly `None` (`NOT_MEASURED`).
"""
import math
import random
from backend.python.compute.counterfactual.cohort import CohortMember, SyntheticCohort
from backend.python.compute.simulation.params import get_default_model_params


class SyntheticCohortGenerator:
    """
    Generates deterministic parameter-perturbation ensembles for ODE scenario exploration.
    Quarantined from clinical decision support and scientific benchmarks.
    """

    @classmethod
    def generate_cohort(cls, patient_data=None, cohort_size=50, seed=42, variance_scale=0.15):
        data = patient_data or {}
        patient_id = str(data.get("id") or data.get("patient_id") or data.get("patientId") or "sandbox-anchor")
        variants = data.get("variants") or []

        rng = random.Random(seed)
        defaults = get_default_model_params()
        p_params = data.get("modelParams") or data.get("model_params") or {}

        raw_v0 = data.get("tumor_volume")
        if raw_v0 is None:
            raw_v0 = p_params.get("V0")
        base_v0 = float(raw_v0) if raw_v0 is not None else float(p_params.get("SS_init", 80.0) + p_params.get("SR_init", 2.0))

        if "resistant_ratio" in p_params and p_params["resistant_ratio"] is not None:
            base_fr = float(p_params["resistant_ratio"])
        elif "SR_init" in p_params and p_params["SR_init"] is not None:
            base_fr = float(p_params["SR_init"]) / max(0.01, base_v0)
        else:
            base_fr = 0.01  # Population fixed prior f_R=0.01; never patient-ID conditional

        base_alpha1 = float(p_params.get("alpha1", defaults["alpha1"]))
        base_alpha2 = float(p_params.get("alpha2", defaults["alpha2"]))
        base_k = float(p_params.get("K", defaults["K"]))
        base_es = float(p_params.get("ES", defaults["ES"]))
        base_er = float(p_params.get("ER", defaults["ER"]))
        base_ke = float(p_params.get("ke", defaults["ke"]))
        base_beta = float(p_params.get("beta", defaults["beta"]))
        base_gamma = float(p_params.get("gamma", defaults["gamma"]))

        # Preserve only actual supplied patient measurements; missing values stay None
        supplied_hrd = data.get("hrd_score")
        supplied_tmb = data.get("tmb")
        if supplied_tmb is None and isinstance(data.get("genomics"), dict):
            supplied_tmb = data["genomics"].get("tumorMutationalBurden")

        primary_variant = None
        if variants:
            first = variants[0]
            primary_variant = first.get("gene") if isinstance(first, dict) else str(first)

        members = []
        for i in range(1, cohort_size + 1):
            member_id = f"sandbox-ensemble-{patient_id}-{i:03d}"

            v0 = round(max(1.0, min(500.0, base_v0 * math.exp(rng.gauss(0, variance_scale)))), 2)
            fr = round(max(0.001, min(0.50, base_fr * (1.0 + rng.gauss(0, variance_scale * 1.5)))), 4)
            alpha1 = round(max(0.01, min(0.20, base_alpha1 * (1.0 + rng.gauss(0, variance_scale)))), 4)
            alpha2 = round(max(0.005, min(alpha1 * 0.95, base_alpha2 * (1.0 + rng.gauss(0, variance_scale)))), 4)
            k_val = round(max(20.0, min(1000.0, base_k * math.exp(rng.gauss(0, variance_scale)))), 1)
            es = round(max(0.01, min(0.50, base_es * (1.0 + rng.gauss(0, variance_scale)))), 4)
            er = round(max(0.0, min(0.05, base_er * (1.0 + rng.gauss(0, variance_scale)))), 4)

            biophysical = {
                "V0": v0,
                "resistant_ratio": fr,
                "alpha1": alpha1,
                "alpha2": alpha2,
                "K": k_val,
                "ES": es,
                "ER": er,
                "ke": base_ke,
                "beta": base_beta,
                "gamma": base_gamma,
                "epistemic_class": "SANDBOX_SIMULATION_HYPOTHESIS",
            }

            molecular = {
                "primary_variant": primary_variant,
                "hrd_score": float(supplied_hrd) if supplied_hrd is not None else None,
                "tmb": float(supplied_tmb) if supplied_tmb is not None else None,
                "missingness_status": "SUPPLIED_ONLY_NO_INVENTED_BIOMARKERS",
            }

            imaging = {
                "tumor_purity": None,
                "til_density": None,
                "heterogeneity_index": None,
                "status": "NOT_MEASURED",
            }

            member = CohortMember(
                member_id=member_id,
                anchor_patient_id=patient_id,
                biophysical_params=biophysical,
                molecular_profile=molecular,
                imaging_profile=imaging,
                weight=1.0,
            )
            members.append(member)

        cohort_id = f"sandbox-ensemble-{patient_id}-s{seed}-n{cohort_size}"
        metadata = {
            "generator": "ParameterSensitivityEnsemble-v2",
            "anchor_patient_id": patient_id,
            "variance_scale": variance_scale,
            "sampling_method": "bounded_ode_parameter_sensitivity",
            "epistemic_class": "SANDBOX_SIMULATION_HYPOTHESIS",
            "retired_from_research_pipeline": True,
            "counts_as_clinical_evidence": False,
            "calibration_status": "uncalibrated_sandbox_only",
        }

        return SyntheticCohort(
            cohort_id=cohort_id,
            anchor_patient_id=patient_id,
            members=members,
            seed=seed,
            metadata=metadata,
        )
