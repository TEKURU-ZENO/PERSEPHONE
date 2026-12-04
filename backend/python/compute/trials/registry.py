"""
Clinical Trials Registry and Orchestration Pipeline for PERSEPHONE.
Coordinates trial ingestion, patient matching, ranking, geographic filtering,
and evidence integration.
"""
import time
from backend.python.compute.trials.trial_registry import TrialRegistry
from backend.python.compute.trials.trial_matcher import TrialMatcher
from backend.python.compute.trials.trial_ranker import TrialRanker
from backend.python.compute.trials.geographic_filter import GeographicFilter

class ClinicalTrialsRegistry:
    """
    Main entry point for Clinical Trials Intelligence compute pipelines.
    """

    @classmethod
    def run_trial_matching_pipeline(cls, patient_profile):
        """
        Runs the end-to-end clinical trial matching and ranking pipeline.
        
        Args:
            patient_profile (dict): Patient demographics, diagnosis, stage, variants, biomarkers.
            
        Returns:
            dict: Comprehensive matching and ranking report.
        """
        start_time = time.perf_counter()

        # 1. Ingest clinical trials
        all_trials = TrialRegistry.get_all_trials()

        # Check if online enrichment is explicitly requested and patient actually has a variant/diagnosis query
        if patient_profile.get("query_online"):
            raw_vars = patient_profile.get("variants") or []
            query_term = None
            if raw_vars:
                first_v = raw_vars[0]
                query_term = first_v.get("gene") if isinstance(first_v, dict) else str(first_v).split()[0]
            elif patient_profile.get("diagnosis") or patient_profile.get("cancer_type"):
                query_term = patient_profile.get("diagnosis") or patient_profile.get("cancer_type")
            if query_term:
                online_res = TrialRegistry.fetch_online_trials(query_term, max_results=3)
                if online_res.get("online"):
                    existing_ids = set([t.get("trialId") for t in all_trials])
                    for ot in online_res.get("trials", []):
                        if ot.get("trialId") not in existing_ids:
                            all_trials.append(ot)

        # 2. Match patient against trial protocols
        matched_results = TrialMatcher.match_patient_to_trials(patient_profile, all_trials)

        # 3. Composite clinical priority ranking
        genomic_context = {
            "actionability_tier": patient_profile.get("biomarker_tier") or None
        }
        ranked_trials = TrialRanker.rank_trials(matched_results, genomic_context=genomic_context)

        # 4. Geographic distance and feasibility tagging (no invented city when omitted)
        patient_country = patient_profile.get("country") or "United States"
        patient_city = patient_profile.get("city") or ""
        geo_annotated = GeographicFilter.annotate_geography(
            ranked_trials,
            patient_country=patient_country,
            patient_city=patient_city
        )

        # Optional distance filter if provided
        allowed_distances = patient_profile.get("allowed_distance_categories")
        if allowed_distances:
            final_trials = GeographicFilter.filter_by_max_distance(geo_annotated, allowed_distances)
        else:
            final_trials = geo_annotated

        # 5. Summary metrics
        total_screened = len(all_trials)
        matched_trials = [
            t for t in final_trials
            if t.get("biomarker_match", False) and not t.get("disqualified", False)
        ]
        total_eligible = len([
            t for t in matched_trials
            if t.get("isEligible", False)
        ])
        match_rate = round(len(matched_trials) / max(total_screened, 1), 3)

        recruiting_matches = [
            t for t in matched_trials
            if t.get("isEligible", False) and "recruiting" in str(t.get("recruitment_status", "")).lower()
        ]
        top_trial = recruiting_matches[0] if recruiting_matches else None
        processing_time_ms = round((time.perf_counter() - start_time) * 1000, 2)

        return {
            "matchedTrials": matched_trials,
            "allScreenedTrials": final_trials,
            "topTrial": top_trial,
            "totalScreened": total_screened,
            "totalEligible": total_eligible,
            "matchRate": match_rate,
            "patientProfile": {
                "cancerType": patient_profile.get("cancer_type", ""),
                "variants": patient_profile.get("variants", []),
                "diagnosis": patient_profile.get("diagnosis", ""),
                "stage": patient_profile.get("stage", "")
            },
            "processingTimeMs": processing_time_ms
        }
