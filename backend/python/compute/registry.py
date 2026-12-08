# Scientific Compute Runtime (SCR) Orchestration Registry
import time
import json
from pathlib import Path
from backend.python.compute.common.logger import logger
from backend.python.compute.common.metrics import profile_compute

# Domain models and validators
from backend.python.compute.common.models.patient import PatientTwin
from backend.python.compute.common.models.simulation import SimulationRequest
from backend.python.compute.common.validation.simulation_validator import SimulationValidator
from backend.python.compute.common.validation.graph_validator import GraphValidator

# Solvers
from backend.python.compute.simulation.core.simulator import simulate_trajectory
from backend.python.compute.graph.pathfinding import find_causal_path

# Graph-RAG v2 Plugins
from backend.python.compute.plugins.graph_rag.query_parser import parse_query_entities
from backend.python.compute.plugins.graph_rag.entity_resolver import resolve_entity
from backend.python.compute.plugins.graph_rag.graph_expander import expand_query_subgraph
from backend.python.compute.plugins.graph_rag.vector_search import search_literature
from backend.python.compute.plugins.graph_rag.context_builder import build_hybrid_context
from backend.python.compute.plugins.graph_rag.evidence_ranker import rank_publications
from backend.python.compute.plugins.graph_rag.grounding import validate_recommendation_grounding
from backend.python.compute.plugins.graph_rag.reasoning_engine import execute_reasoning_rules

# Optimization Platform imports
from backend.python.compute.optimization.training.trainer import train_optimization_policy
from backend.python.compute.optimization.inference.infer import run_policy_inference
from backend.python.compute.optimization.evaluation.metrics import evaluate_trajectory_metrics
from backend.python.compute.optimization.experiments.tracker import ExperimentTracker
from backend.python.compute.optimization.benchmark.runner import execute_benchmark_suite

# Validation Platform imports
from backend.python.compute.clinical_validation.validation.metrics import calculate_goodness_of_fit
from backend.python.compute.clinical_validation.reports.markdown import generate_validation_markdown_report

# CAIR imports
from backend.python.compute.ai_runtime.cair import ClinicalAIRuntime
from backend.python.compute.ai_runtime.registry.providers import NoModelConfigured, ProviderRegistry
from backend.python.compute.ai_runtime.health.provider_health import ProviderHealthMonitor
from backend.python.compute.ai_runtime.observability.metrics import TokenAccountingTelemetry
from backend.python.compute.ai_runtime.agents.runtime import AgentCouncilRuntime


# Genomic Intelligence & Pharmacogenomics imports
from backend.python.compute.genomics.registry import GenomicsRegistry
from backend.python.compute.pharmacogenomics.registry import PharmacogenomicsRegistry

# Clinical Trials Intelligence Platform imports
from backend.python.compute.trials.registry import ClinicalTrialsRegistry

# Tumor Intelligence Layer imports
from backend.python.compute.tumor_intelligence.cancer_registry import CancerSpecialistRegistry
from backend.python.compute.tumor_intelligence.registry import TumorIntelligenceRegistry

# Clinical Monitoring & Longitudinal Intelligence imports
from backend.python.compute.governance.validation.drift import DriftDetector
from backend.python.compute.monitoring.registry import MonitoringRegistry

# Response Intelligence Platform imports
from backend.python.compute.response_intelligence.registry import ResponseIntelligenceRegistry

# Counterfactual Research Platform imports
from backend.python.compute.counterfactual.registry import CounterfactualRegistry

# Research Intelligence Platform imports
from backend.python.compute.research_intelligence.registry import ResearchIntelligenceRegistry

# Governance Platform imports
from backend.python.compute.governance.registry import GovernanceRegistry

# PERSEPHONE OS Runtime imports
from backend.python.compute.os.registry import OSRegistry

class ComputeRegistry:
  @staticmethod
  def run_simulation(data):
    """
    Validates, routes, profiles, and executes RK4 trajectory simulation.
    """
    start = time.perf_counter()
    logger.info("SCR: Initiating trajectory simulation request")

    request = SimulationRequest.from_json(data)
    SimulationValidator.validate(request)

    result = simulate_trajectory(request.patient, request.strategy, request.control_params)
    logger.info(f"SCR: Trajectory simulation completed. TTP = {result.time_to_progression} days")

    from backend.python.compute.simulation.params import get_parameter_provenance
    metrics = profile_compute(start, algorithm="RK4_LotkaVolterra")
    merged_overrides = {**(request.patient.model_params or {}), **(request.control_params or {})}

    return {
      "result": result.to_json(),
      "epistemic_class": "SANDBOX_SIMULATION_HYPOTHESIS",
      "parameter_provenance": get_parameter_provenance(merged_overrides),
      "simulation_notice": (
        "Sandbox simulation only: Lotka-Volterra trajectories under uncalibrated parameters "
        "do not predict individual clinical outcomes. Use /twin/calibrate-forecast when >= 3 "
        "serial patient measurements are available."
      ),
      "metadata": metrics
    }

  @staticmethod
  def run_graph_path(data):
    """
    Validates, routes, profiles, and executes causal pathway tracing.
    """
    start = time.perf_counter()
    patient_id = data.get('patientId', '')
    logger.info(f"SCR: Tracing causal pathway for patient: {patient_id}")

    GraphValidator.validate(patient_id)

    nodes, edges = find_causal_path(patient_id, data.get("variants"))
    logger.info(f"SCR: Pathway traced. Nodes: {len(nodes)}, Edges: {len(edges)}")

    metrics = profile_compute(start, algorithm="BKG_CausalPathfind", additional_metadata={"nodesCount": len(nodes)})

    return {
      "result": {
        "nodes": nodes,
        "edges": edges
      },
      "metadata": metrics
    }

  @staticmethod
  def run_graph_rag(data):
    """
    Coordinates the full Graph-RAG v2 pipeline.
    """
    start = time.perf_counter()
    query_text = data.get('query', '')
    patient_raw = data.get('patient', {})
    logger.info(f"SCR: Running Graph-RAG v2 query: '{query_text}'")

    # 1. Parse patient twin domain
    patient = PatientTwin.from_json(patient_raw)

    # 2. Query parsing & entity resolution
    parsed = parse_query_entities(query_text)
    resolved_drugs = [resolve_entity(d) for d in parsed["drugs"]]
    resolved_genes = [resolve_entity(g) for g in parsed["genes"]]
    resolved_muts = [resolve_entity(m) for m in parsed["mutations"]]
    
    resolved_entities = {
      "drugs": resolved_drugs,
      "genes": resolved_genes,
      "mutations": resolved_muts,
      "diseases": parsed["diseases"]
    }

    # 3. Knowledge Graph Expansion
    nodes, edges = expand_query_subgraph(resolved_entities)

    # 4. Semantic literature search (Cosine similarity)
    literature_matches = search_literature(query_text)

    # 5. Simulation & Counterfactual inputs (re-simulated locally inside SCR)
    sim_params = {
      "duration": 180,
      "mtdDose": 10,
      "dosingInterval": 7
    }
    
    sim_result = simulate_trajectory(patient, "adaptive", sim_params)
    sim_json = sim_result.to_json()
    
    # 6. Context Builder
    context = build_hybrid_context(patient, sim_json, None, nodes, literature_matches)

    # 7. Evidence Ranking
    ranked_pubs = rank_publications(literature_matches)

    # 8. Grounding Validation
    target_drug = resolved_drugs[0] if resolved_drugs else "Unknown"
    target_mut = resolved_muts[0] if resolved_muts else "Unknown"
    if target_mut == "Unknown" and patient.variants:
      variant_term = patient.variants[0].get("variant", "")
      target_mut = resolve_entity(variant_term)
    
    # Run validator
    grounding = validate_recommendation_grounding(
      target_drug, 
      target_mut, 
      patient.diagnosis, 
      context["assembledText"], 
      nodes
    )

    # 9. Reasoning Engine
    recommendation = execute_reasoning_rules(patient, resolved_entities, ranked_pubs, grounding)

    # 10. Profile Latency
    metrics = profile_compute(
      start, 
      algorithm="GraphRAG_v2", 
      additional_metadata={
        "contextLength": context["charLength"],
        "retrievedDocs": len(literature_matches),
        "graphNodes": len(nodes),
        "graphEdges": len(edges)
      }
    )

    logger.info(f"SCR: Graph-RAG pipeline completed. Latency: {metrics['executionTimeMs']} ms")

    return {
      "recommendation": recommendation,
      "context": context,
      "citations": ranked_pubs,
      "grounding": grounding,
      "metadata": metrics
    }

  @staticmethod
  def run_optimization_train(data):
    """
    Trains a Deep Q-Network policy on a patient twin.
    """
    start = time.perf_counter()
    patient_raw = data.get('patient', {})
    epochs = int(data.get('epochs', 5))
    patient = PatientTwin.from_json(patient_raw)
    
    logger.info(f"SCR: Initiating PyTorch policy optimization training for twin: {patient.patient_id}")
    
    # Train policy
    train_results = train_optimization_policy(patient, epochs=epochs)
    
    # Evaluate final policy metrics
    final_trajectory = run_policy_inference(patient, "dqn")
    final_metrics = evaluate_trajectory_metrics(final_trajectory)
    
    # Log run in experiment tracker
    run_name = ExperimentTracker.log_experiment_run(
      patient, 
      "dqn", 
      final_metrics, 
      train_results["rewards"], 
      train_results["losses"], 
      hyperparameters={"lr": 0.005, "gamma": 0.99, "epochs": epochs}
    )
    
    metrics = profile_compute(start, algorithm="RL_Policy_Train", additional_metadata={"runName": run_name})
    
    return {
      "runName": run_name,
      "rewards": train_results["rewards"],
      "losses": train_results["losses"],
      "finalMetrics": final_metrics,
      "metadata": metrics
    }

  @staticmethod
  def run_optimization_infer(data):
    """
    Runs forward trajectory inference under a selected policy.
    """
    start = time.perf_counter()
    patient_raw = data.get('patient', {})
    policy_name = data.get('policy', 'adaptive')
    control_params = data.get('controlParams', {})
    patient = PatientTwin.from_json(patient_raw)
    
    logger.info(f"SCR: Running policy inference '{policy_name}' for twin: {patient.patient_id}")
    
    trajectory = run_policy_inference(patient, policy_name, control_params)
    final_metrics = evaluate_trajectory_metrics(trajectory)
    
    metrics = profile_compute(start, algorithm=f"Policy_Infer_{policy_name}")
    
    from backend.python.compute.optimization.inference.policy_loader import load_policy_regimen
    return {
      "trajectory": trajectory,
      "metrics": final_metrics,
      "policy_weights": load_policy_regimen(policy_name, patient.patient_id).weights,
      "simulation_notice": "Simulation only: the tumour model is a Lotka-Volterra competition model whose parameters cannot be identified from PSA alone (see research/results/phase3_report.md). A policy result shows the method, not that any schedule would help a patient.",
      "metadata": metrics
    }

  @staticmethod
  def run_optimization_benchmark(data):
    """
    Runs full comparative benchmark suite across all policies.
    """
    start = time.perf_counter()
    patient_raw = data.get('patient', {})
    control_params = data.get('controlParams', {})
    patient = PatientTwin.from_json(patient_raw)
    
    logger.info(f"SCR: Running multi-policy benchmark suite for twin: {patient.patient_id}")
    
    benchmark = execute_benchmark_suite(patient, control_params)
    metrics = profile_compute(start, algorithm="Policy_Benchmark")
    
    from backend.python.compute.optimization.inference.policy_loader import load_policy_regimen
    return {
      "comparison": benchmark["comparison"],
      "markdownReport": benchmark["markdownReport"],
      "policy_weights": {name: load_policy_regimen(name, patient.patient_id).weights for name in ("dqn", "actor_critic")},
      "simulation_notice": "Simulation only: the tumour model is a Lotka-Volterra competition model whose parameters cannot be identified from PSA alone (see research/results/phase3_report.md). A policy result shows the method, not that any schedule would help a patient.",
      "metadata": metrics
    }

  @staticmethod
  def run_validation_ias_benchmark():
    """
    Returns authentic Bruchovsky 2006 / Tanaka 2010 Patient #1 fit and benchmark data.
    """
    start = time.perf_counter()
    summary_path = Path(__file__).resolve().parents[3] / "research" / "results" / "ias_benchmark_summary.json"
    if summary_path.is_file():
      with open(summary_path, "r", encoding="utf-8") as fp:
        raw_data = json.load(fp)
      p1_fit = raw_data.get("patient1_fit", {})
      metrics = profile_compute(start, algorithm="Validation_IAS_Benchmark")
      return {
        "status": "success",
        "label": "Prostate Cancer IAS Benchmark (Bruchovsky 2006, Patient #1)",
        "patientId": p1_fit.get("patient_id", "1"),
        "cohort": p1_fit.get("cohort", "Bruchovsky_et_al"),
        "logPsaRmse": p1_fit.get("log_psa_rmse"),
        "conditionNumber": p1_fit.get("condition_number"),
        "fittedParameters": p1_fit.get("fitted_parameters", {}),
        "confidenceIntervals95": p1_fit.get("confidence_intervals_95", {}),
        "collinearPairs": p1_fit.get("collinear_pairs", []),
        "unidentifiableParameters": p1_fit.get("unidentifiable_parameters", []),
        "clinicalMeasurements": p1_fit.get("observed_psa", []),
        "predictedTrajectory": p1_fit.get("predicted_psa", []),
        "benchmarkSummary": raw_data.get("prediction_benchmark", {}).get("summary_by_model", {}),
        "metadata": metrics
      }
    else:
      from backend.python.compute.clinical_validation.calibration.ias_loader import load_all_ias_patients
      from backend.python.compute.clinical_validation.calibration.fit_ias import fit_ias_patient
      all_p = load_all_ias_patients()
      p1 = [p for p in all_p if p.patient_id == "1"][0]
      fit_res = fit_ias_patient(p1, cycle_nums=[1], n_restarts=10, run_profile_likelihood=False)
      metrics = profile_compute(start, algorithm="Validation_IAS_Benchmark")
      return {
        "status": "success",
        "label": "Prostate Cancer IAS Benchmark (Bruchovsky 2006, Patient #1)",
        "patientId": fit_res.patient_id,
        "cohort": fit_res.cohort,
        "logPsaRmse": fit_res.log_psa_rmse,
        "conditionNumber": fit_res.condition_number,
        "fittedParameters": fit_res.fitted_parameters,
        "confidenceIntervals95": fit_res.confidence_intervals_95,
        "collinearPairs": fit_res.collinear_pairs,
        "unidentifiableParameters": fit_res.unidentifiable_parameters,
        "clinicalMeasurements": fit_res.observed_psa,
        "predictedTrajectory": fit_res.predicted_psa,
        "metadata": metrics
      }


  @staticmethod
  def run_ai_generate(data):
    """
    Invokes the Clinical AI Runtime (CAIR) structured response generator.
    """
    start = time.perf_counter()
    prompt = data.get('prompt', 'Perform clinical validation check.')
    system_instruction = data.get('systemInstruction')
    capability = data.get('capability', 'json_mode')
    
    logger.info(f"SCR: Resolving model routing and executing CAIR generation")
    
    try:
      response_json = ClinicalAIRuntime.generate_structured_response(
        prompt,
        capability=capability,
        system_instruction=system_instruction
      )
    except NoModelConfigured as err:
      return {"response": None, "error": str(err), "metadata": profile_compute(start, algorithm="CAIR_Completion")}

    metrics = profile_compute(start, algorithm="CAIR_Completion")
    return {
      "response": response_json,
      "metadata": metrics
    }

  @staticmethod
  def run_ai_settings(data):
    """
    Configures switchable providers and API credentials, pings statuses, and reads usage stats.
    """
    start = time.perf_counter()
    action = data.get('action', 'get') # 'get' or 'set'
    
    if action == 'set':
      active_provider = data.get('activeProvider')
      if active_provider:
        ProviderRegistry.set_active_provider(active_provider)
        logger.info(f"SCR: Active CAIR provider updated to: {active_provider}")
        
      keys = data.get('keys', {})
      for name, key in keys.items():
        if key:
          ProviderRegistry.set_api_key(name, key)
          
      # Run a test health ping if updating key
      pings = data.get('pings', [])
      for name in pings:
        ProviderHealthMonitor.ping_provider(name)
        
    health = ProviderHealthMonitor.get_health_report()
    telemetry = TokenAccountingTelemetry.get_accumulated_summary()
    
    metrics = profile_compute(start, algorithm="CAIR_Settings_Sync")
    return {
      "activeProvider": ProviderRegistry.get_active_provider_name(),
      "health": health,
      "telemetry": telemetry,
      "metadata": metrics
    }

  @staticmethod
  def run_board_debate(data):
    """
    Orchestrates the 14-agent council debate sequence using shared blackboard state.
    Supports mode='rule-based' and mode='llm_gate'.
    """
    start = time.perf_counter()
    patient_raw = data.get("patient", {})
    mode = data.get("mode", "rule-based")
    logger.info(f"SCR: Running autonomous clinical debate in mode: {mode}")
    
    debate_results = AgentCouncilRuntime.run_debate(patient_raw, mode=mode)
    
    metrics = profile_compute(start, algorithm=f"Agent_Council_Debate_{mode}")
    return {
      "mode": mode,
      "debateTranscript": debate_results["debateTranscript"],
      "agentMetrics": debate_results["agentMetrics"],
      "consensusStatus": debate_results["consensusStatus"],
      "finalDecision": debate_results["finalDecision"],
      "failedAgents": debate_results["failedAgents"],
      "provider": debate_results["provider"],
      "notice": debate_results["notice"],
      "metadata": metrics
    }

  @staticmethod
  def run_evidence_recommend(data):
    """
    Clinical Evidence Agent recommendation pipeline supporting rule-based and LLM+gate modes.
    """
    start = time.perf_counter()
    mode = data.get("mode", "llm_gate")
    patient_raw = data.get("patient", {})
    target_drug = data.get("target_drug_or_query")
    
    from backend.python.compute.clinical_evidence.evidence_agent import EvidenceAgent
    from backend.python.compute.clinical_evidence.patient_input import required_patient_fields
    from backend.python.compute.clinical_evidence.schemas import PatientClinicalProfile

    profile = PatientClinicalProfile(
      patient_id=patient_raw.get("id"),
      **required_patient_fields(patient_raw),
      germline_variants=patient_raw.get("germline_variants", []),
      prior_therapies=patient_raw.get("prior_therapies", patient_raw.get("priorTherapies", [])),
      allergies_hypersensitivities=patient_raw.get("allergies_hypersensitivities", []),
      organ_function=patient_raw.get("organ_function") or patient_raw.get("organFunction") or patient_raw.get("labs") or {},
      current_medications=patient_raw.get("current_medications", patient_raw.get("currentMedications", [])),
    )
    
    # Language models answer through the evidence pipeline, so they answer only from what it retrieved.
    from backend.python.compute.evidence_rag import EvidencePipeline, select_provider
    if mode == "evidence_dag" or (mode == "llm_gate" and select_provider()):
      dag = EvidencePipeline().run(profile, target_drug)
      metrics = profile_compute(start, algorithm="Evidence_DAG")
      return {
        "mode": mode,
        "recommendation": dag.recommendation.model_dump(mode="json"),
        "evidence_dag": dag.model_dump(mode="json"),
        "metadata": metrics
      }

    enforce_gate = (mode != "rule-based-ungated")
    agent = EvidenceAgent()
    rec = agent.generate_recommendation(profile, target_drug_or_query=target_drug, enforce_safety_gate=enforce_gate)
    metrics = profile_compute(start, algorithm=f"Evidence_Recommend_{mode}")
    return {
      "mode": mode,
      "recommendation": rec.model_dump(),
      "metadata": metrics
    }

  @staticmethod
  def run_genomic_analysis(data):
    """
    Validates, routes, profiles, and executes the genomic intelligence pipeline.
    Annotates variants, enriches pathways, scores biomarkers, classifies signatures.
    """
    start = time.perf_counter()
    patient_variants = {
      "genes": data.get("genes") or [],
      "variant_count": data.get("variant_count", data.get("variantCount")),
      "microsatellite_loci": data.get("microsatelliteLoci", None)
    }
    logger.info(f"SCR: Running genomic analysis pipeline for {len(patient_variants['genes'])} genes")

    result = GenomicsRegistry.run_genomic_pipeline(patient_variants)

    metrics = profile_compute(start, algorithm="Genomic_Analysis")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_pharmacogenomics(data):
    """
    Validates, routes, profiles, and executes the pharmacogenomics pipeline.
    Resolves drug-gene interactions, predicts sensitivity, maps resistance, estimates synergy.
    """
    start = time.perf_counter()
    gene_variants = data.get("genes") or []
    drug_candidates = data.get("drugCandidates", None)
    logger.info(f"SCR: Running pharmacogenomics pipeline for {len(gene_variants)} genes")

    result = PharmacogenomicsRegistry.run_pharmacogenomics_pipeline(
      gene_variants=gene_variants,
      drug_candidates=drug_candidates
    )

    metrics = profile_compute(start, algorithm="Pharmacogenomics")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_trial_matching(data):
    """
    Validates, routes, profiles, and executes clinical trial matching and ranking.
    """
    start = time.perf_counter()
    patient_profile = {
      "cancer_type": data.get("cancerType") or data.get("cancer_type", ""),
      "variants": data.get("variants", []),
      "diagnosis": data.get("diagnosis", ""),
      "stage": data.get("stage", ""),
      "biomarker_tier": data.get("biomarkerTier", ""),
      "microsatellite_status": data.get("microsatelliteStatus") or data.get("microsatellite_status", ""),
      "prior_therapies": data.get("priorTherapies") or data.get("prior_therapies", []),
      "age": data.get("age"),
      "ecog": data.get("ecog"),
      "country": data.get("country", "United States"),
      "city": data.get("city", ""),
      "allowed_distance_categories": data.get("allowedDistanceCategories", None),
      "query_online": data.get("queryOnline", False)
    }
    logger.info(f"SCR: Running clinical trial matching for {patient_profile['diagnosis']} ({patient_profile['variants']})")

    result = ClinicalTrialsRegistry.run_trial_matching_pipeline(patient_profile)

    metrics = profile_compute(start, algorithm="Clinical_Trials_Matching")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_monitoring_timeline(data):
    """
    Validates, routes, and executes longitudinal timeline extraction.
    """
    start = time.perf_counter()
    patient_id = data.get("patientId") or data.get("id")
    logger.info(f"SCR: Fetching longitudinal timeline for {patient_id}")
    result = MonitoringRegistry.get_timeline(patient_id, data.get("timeline"))
    metrics = profile_compute(start, algorithm="Longitudinal_Timeline")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_monitoring_response(data):
    """
    Validates, routes, and executes RECIST 1.1 longitudinal response evaluation.
    """
    start = time.perf_counter()
    patient_id = data.get("patientId") or data.get("id")
    logger.info(f"SCR: Evaluating longitudinal response for {patient_id}")
    result = MonitoringRegistry.get_response(patient_id, data.get("timeline"))
    metrics = profile_compute(start, algorithm="Response_Evaluation")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_monitoring_alerts(data):
    """
    Validates, routes, and executes clinical alert stream generation.
    """
    start = time.perf_counter()
    patient_id = data.get("patientId") or data.get("id")
    logger.info(f"SCR: Generating clinical alerts for {patient_id}")
    result = MonitoringRegistry.get_alerts(patient_id, data.get("timeline"))
    metrics = profile_compute(start, algorithm="Clinical_Alerts")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_response_prediction(data):
    """
    Validates, routes, and executes treatment response prediction and kinetics.
    """
    start = time.perf_counter()
    proposed_drug = data.get("proposed_drug") or data.get("drug")
    logger.info(f"SCR: Predicting response for candidate therapy: {proposed_drug}")
    result = ResponseIntelligenceRegistry.predict_response(data, proposed_drug=proposed_drug)
    metrics = profile_compute(start, algorithm="Response_Prediction")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_response_biomarkers(data):
    """
    Validates, routes, and computes multimodal digital and composite biomarkers.
    """
    start = time.perf_counter()
    logger.info("SCR: Synthesizing multimodal digital and composite biomarkers")
    result = ResponseIntelligenceRegistry.extract_biomarkers(data)
    metrics = profile_compute(start, algorithm="Digital_Biomarkers")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_response_resistance(data):
    """
    Validates, routes, and executes resistance mechanism and escape pathway forecasting.
    """
    start = time.perf_counter()
    logger.info("SCR: Analyzing resistance mechanisms and escape pathways")
    result = ResponseIntelligenceRegistry.analyze_resistance(data)
    metrics = profile_compute(start, algorithm="Resistance_Forecasting")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_counterfactual_cohort(data):
    """
    Validates, routes, and generates parameterized synthetic cohorts.
    """
    start = time.perf_counter()
    logger.info("SCR: Generating synthetic digital twin cohort")
    cohort_size = int(data.get("cohort_size", 50))
    seed = int(data.get("seed", 42))
    variance_scale = float(data.get("variance_scale", 0.15))
    result = CounterfactualRegistry.generate_synthetic_cohort(
      patient_data={**(data.get("patient") or {}), **data},
      cohort_size=cohort_size,
      seed=seed,
      variance_scale=variance_scale
    )
    metrics = profile_compute(start, algorithm="Synthetic_Cohort_Generation")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_counterfactual_simulation(data):
    """
    Validates, routes, and simulates multi-arm counterfactual scenarios over synthetic cohorts.
    """
    start = time.perf_counter()
    logger.info("SCR: Executing multi-arm counterfactual scenario simulation")
    result = CounterfactualRegistry.simulate_counterfactual_scenario(data)
    metrics = profile_compute(start, algorithm="Counterfactual_Simulation")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_counterfactual_comparison(data):
    """
    Validates, routes, and executes full counterfactual comparative analysis with uncertainty.
    """
    start = time.perf_counter()
    logger.info("SCR: Running full counterfactual comparative outcomes and causal manifests")
    result = CounterfactualRegistry.run_full_counterfactual_comparison(data)
    metrics = profile_compute(start, algorithm="Counterfactual_Comparison")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_research_evidence_graph(data):
    """
    Validates, routes, and assembles the authoritative ClinicalEvidenceGraph.
    """
    start = time.perf_counter()
    logger.info("SCR: Assembling first-class ClinicalEvidenceGraph")
    patient = data.get("patient") or data.get("patient_data") or {"id": data.get("patientId")}
    drug = data.get("drug") or data.get("proposed_drug")
    result = ResearchIntelligenceRegistry.assemble_evidence_graph(patient, drug)
    metrics = profile_compute(start, algorithm="Evidence_Graph_Assembly")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_research_claims(data):
    """
    Validates, routes, and verifies ClinicalClaims with the GroundingGate.
    """
    start = time.perf_counter()
    logger.info("SCR: Running GroundingGate on ClinicalClaims")
    patient = data.get("patient") or data.get("patient_data") or {"id": data.get("patientId")}
    drug = data.get("drug") or data.get("proposed_drug")
    graph_res = ResearchIntelligenceRegistry.assemble_evidence_graph(patient, drug)
    result = {
      "claims": graph_res.get("claims", []),
      "patient_context": graph_res.get("patient_context", {})
    }
    metrics = profile_compute(start, algorithm="Claim_Grounding_Gate")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_research_literature(data):
    """
    Validates, routes, and queries literature with canonical IDs and orthogonal grading.
    """
    start = time.perf_counter()
    logger.info("SCR: Executing multi-stage literature query and citation extraction")
    result = ResearchIntelligenceRegistry.query_literature(data)
    metrics = profile_compute(start, algorithm="Literature_Retrieval")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_research_guidelines(data):
    """
    Validates, routes, and evaluates versioned guidelines (NCCN, ASCO, ESMO).
    """
    start = time.perf_counter()
    logger.info("SCR: Evaluating versioned clinical practice guidelines")
    result = ResearchIntelligenceRegistry.evaluate_guidelines(data)
    metrics = profile_compute(start, algorithm="Guideline_Evaluation")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_research_contradictions(data):
    """
    Validates, routes, and scans for 6-category clinical evidence contradictions.
    """
    start = time.perf_counter()
    logger.info("SCR: Scanning clinical evidence contradictions and population mismatches")
    result = ResearchIntelligenceRegistry.detect_contradictions(data)
    metrics = profile_compute(start, algorithm="Contradiction_Detection")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  @staticmethod
  def run_research_provenance(data):
    """
    Validates, routes, and computes hierarchical Merkle lineage proofs.
    """
    start = time.perf_counter()
    logger.info("SCR: Resolving hierarchical Merkle provenance lineage")
    result = ResearchIntelligenceRegistry.trace_provenance(data)
    metrics = profile_compute(start, algorithm="Provenance_Lineage_Tracing")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_governance_safety(data):
    """
    Evaluates clinical safety rules, organ clearances, contraindications, and escalation protocols.
    """
    start = time.perf_counter()
    logger.info("SCR: Evaluating clinical safety rules & contraindications")
    patient = data.get("patient") or data.get("patient_data") or {"id": data.get("patientId")}
    drug = data.get("drug") or data.get("proposed_drug")
    result = GovernanceRegistry.evaluate_safety(patient, drug)
    metrics = profile_compute(start, algorithm="Governance_Safety_Evaluation")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_governance_abstention(data):
    """
    Evaluates multimodal cross-signal concordance, uncertainty calibration, and emits deterministic
    Clinical Abstention decisions (APPROVED / CAUTION_OVERRIDE / ABSTAIN).
    """
    start = time.perf_counter()
    logger.info("SCR: Evaluating deterministic clinical abstention gate")
    patient = data.get("patient") or data.get("patient_data") or {"id": data.get("patientId")}
    drug = data.get("drug") or data.get("proposed_drug")
    imaging = data.get("imaging") or data.get("imaging_signals") or {}
    monitoring = data.get("monitoring") or data.get("monitoring_signals") or {}
    result = GovernanceRegistry.evaluate_abstention(patient, drug, imaging, monitoring)
    metrics = profile_compute(start, algorithm="Clinical_Abstention_Engine")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_governance_validation(data):
    """
    Executes multimodal consistency, claim factuality, and calibration error calculations.
    """
    start = time.perf_counter()
    logger.info("SCR: Auditing multimodal consistency, factuality & calibration")
    patient = data.get("patient") or data.get("patient_data") or {"id": data.get("patientId")}
    imaging = data.get("imaging") or data.get("imaging_signals") or {}
    monitoring = data.get("monitoring") or data.get("monitoring_signals") or {}
    claims = data.get("claims") or []
    drug = data.get("drug") or data.get("proposed_drug")
    result = GovernanceRegistry.validate_consistency(patient, imaging, monitoring, claims, drug)
    metrics = profile_compute(start, algorithm="Governance_Multimodal_Validation")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_governance_drift(data):
    """
    Audits runtime feature drift (PSI and KS distance) against reference baseline distributions.
    """
    start = time.perf_counter()
    logger.info("SCR: Auditing population stability index & covariate drift")
    result = DriftDetector.evaluate_feature_drift(data.get("features") or {}, data.get("baseline"))
    metrics = profile_compute(start, algorithm="Population_Drift_Audit")
    return {
      "result": result,
      "metadata": metrics
    }

  @staticmethod
  def run_governance_audit(data):
    """
    Executes full governance pipeline and emits immutable GovernanceDecision and audit certificates.
    """
    start = time.perf_counter()
    logger.info("SCR: Executing full governance pipeline & issuing GovernanceDecision certificate")
    result = GovernanceRegistry.run_full_governance_pipeline(data)
    metrics = profile_compute(start, algorithm="Governance_Audit_Pipeline")
    return {
      "result": result,
      "metadata": metrics
    }

  # =========================================================================
  # Phase 20: PERSEPHONE OS Runtime & Kernel Entrypoints
  # =========================================================================

  @staticmethod
  def run_os_pipeline(data):
    """
    Executes a complete clinical case through the PersephoneKernel DAG runtime.
    """
    return OSRegistry.run_pipeline(data)

  @staticmethod
  def run_os_health(data=None):
    """
    Returns the authoritative system observability and plane health snapshot.
    """
    return OSRegistry.get_health(data)

  @staticmethod
  def run_os_planes(data=None):
    """
    Returns the 5 Planes topology and AgentSpec dependency graph.
    """
    return OSRegistry.get_planes(data)

  @staticmethod
  def run_os_events(data=None):
    """
    Returns recent events from the OSEventBus stream.
    """
    return OSRegistry.get_events(data)

  @staticmethod
  def run_os_manifest(data):
    """
    Generates an ExperimentManifest and computes its SHA-256 integrity seal.
    """
    return OSRegistry.generate_manifest(data)

  @staticmethod
  def run_os_replay(data):
    """
    Executes deterministic case replay and validates mathematical parity.
    """
    return OSRegistry.replay_case(data)

  @staticmethod
  def run_cancer_catalog():
    """
    Lists every cancer type and which parts of its specialist exist.
    """
    return CancerSpecialistRegistry.catalog()

  @staticmethod
  def run_cancer_detail(code):
    """
    Returns one cancer's validation results and gene lists, starting training if it is missing.
    """
    return CancerSpecialistRegistry.detail(code)

  @staticmethod
  def run_cancer_genes(code, gene):
    """
    Looks up a gene in one cancer's genome-wide table.
    """
    return CancerSpecialistRegistry.genes(code, gene)

  @staticmethod
  def run_cancer_score(data):
    """
    Scores an expression profile with the specialist for its cancer type.
    """
    return CancerSpecialistRegistry.score(data)

  @staticmethod
  def run_tumor_intelligence_status():
    """
    Reports model readiness and validation results, starting training if a model is missing.
    """
    return TumorIntelligenceRegistry.status()

  @staticmethod
  def run_tumor_intelligence_patients():
    """
    Lists IAS cohort patients available to the intensity simulator.
    """
    return TumorIntelligenceRegistry.list_patients()

  @staticmethod
  def run_tumor_intelligence_simulate(data):
    """
    Personalizes the intensity model to a patient and projects a future schedule.
    """
    return TumorIntelligenceRegistry.simulate(data)

  @staticmethod
  def run_tumor_intelligence_classify(data):
    """
    Classifies a breast mass from fine-needle-aspirate nuclear features.
    """
    return TumorIntelligenceRegistry.classify_mass(data)

  # =========================================================================
  # Multimodal Ingestion, Calibrated Twin, Outcomes, Imaging & CellGemma Gates
  # =========================================================================

  @staticmethod
  def run_fhir_ingest(data):
    start = time.perf_counter()
    from backend.python.compute.ingestion.fhir_mcode import ingest_fhir_bundle
    bundle = data.get("bundle") or data
    source_ds = data.get("source_dataset", "FHIR_R4_BUNDLE")
    case_record = ingest_fhir_bundle(bundle, source_dataset=source_ds)
    return {"result": case_record, "case": case_record, "metadata": profile_compute(start, algorithm="FHIR_R4_mCODE_Ingest")}

  @staticmethod
  def run_fhir_export(data):
    start = time.perf_counter()
    from backend.python.compute.ingestion.fhir_mcode import export_case_to_fhir_bundle
    case_data = data.get("patient") or data.get("case") or data
    gov = data.get("governance")
    bundle = export_case_to_fhir_bundle(case_data, governance_decision=gov)
    return {"result": bundle, "bundle": bundle, "metadata": profile_compute(start, algorithm="FHIR_R4_Export")}

  @staticmethod
  def run_calibrated_twin_forecast(data):
    start = time.perf_counter()
    from backend.python.compute.simulation.calibrated_twin import calibrate_and_forecast_patient
    res = calibrate_and_forecast_patient(data)
    return {"result": res, "metadata": profile_compute(start, algorithm="Patient_Calibrated_Twin")}

  @staticmethod
  def run_validated_outcomes(data):
    start = time.perf_counter()
    res = ResponseIntelligenceRegistry.predict_validated_outcomes(data)
    return {"result": res, "metadata": profile_compute(start, algorithm="Validated_Outcome_Engine")}

  @staticmethod
  def run_imaging_dicom(data):
    start = time.perf_counter()
    from backend.python.compute.imaging.dicom_engine import RadiologyRegistry
    res = RadiologyRegistry.analyze_dicom(data)
    return {"result": res, "metadata": profile_compute(start, algorithm="DICOM_Lesion_Segmentation")}

  @staticmethod
  def run_imaging_recist(data):
    start = time.perf_counter()
    from backend.python.compute.imaging.dicom_engine import RadiologyRegistry
    res = RadiologyRegistry.evaluate_longitudinal_recist(data)
    return {"result": res, "metadata": profile_compute(start, algorithm="RECIST_1_1_Longitudinal")}

  @staticmethod
  def run_pathology_tile(data):
    start = time.perf_counter()
    from backend.python.compute.pathology.wsi_engine import PathologyRegistry
    res = PathologyRegistry.analyze_slide_tile(data)
    return {"result": res, "metadata": profile_compute(start, algorithm="Pathology_HE_Deconvolution")}

  @staticmethod
  def run_evidence_freshness():
    start = time.perf_counter()
    from backend.python.compute.evidence_rag.freshness import EvidenceFreshnessMonitor
    res = EvidenceFreshnessMonitor.get_snapshot_status()
    return {"result": res, "metadata": profile_compute(start, algorithm="Evidence_Freshness_Audit")}

  @staticmethod
  def run_cellgemma_gates():
    start = time.perf_counter()
    from backend.python.compute.cell_response.gates import evaluate_all_cellgemma_gates
    res = evaluate_all_cellgemma_gates()
    return {"result": res, "metadata": profile_compute(start, algorithm="CellGemma_6Gate_Audit")}

  @staticmethod
  def run_benchmark_registry():
    start = time.perf_counter()
    from backend.python.compute.clinical_validation.benchmark_registry import BenchmarkRegistry
    res = BenchmarkRegistry.load_portfolio()
    return {"result": res, "metadata": profile_compute(start, algorithm="Benchmark_Registry_Load")}

  # =========================================================================
  # Security, RBAC & Encrypted Case Store Endpoints (Workstream N)
  # =========================================================================

  @staticmethod
  def run_security_status():
    import os
    start = time.perf_counter()
    from backend.python.compute.security.auth_rbac import ROLE_PERMISSIONS
    from backend.python.compute.security.case_store import EncryptedCaseStore
    store = EncryptedCaseStore()
    intact, audit_entries = store.verify_audit_chain()
    return {
      "result": {
        "encryption_at_rest": "AES-256-GCM (PBKDF2-HMAC-SHA256, 200k iterations)",
        "require_auth_strict": os.getenv("PERSEPHONE_REQUIRE_AUTH", "0").strip() in ("1", "true", "TRUE", "yes"),
        "roles_supported": sorted(ROLE_PERMISSIONS.keys()),
        "audit_chain_intact": intact,
        "audit_log_entries": audit_entries,
        "deidentification_gate": "HIPAA_SAFE_HARBOR_ACTIVE",
      },
      "metadata": profile_compute(start, algorithm="Security_Status_Check"),
    }

  @staticmethod
  def run_security_issue_token(data):
    start = time.perf_counter()
    from backend.python.compute.security.auth_rbac import SecurityTokenManager
    issued = SecurityTokenManager.issue_token(
      actor_id=data.get("actor_id") or data.get("user") or "workstation-user",
      role=data.get("role", "researcher"),
      case_scopes=data.get("scopes"),
      ttl_seconds=int(data.get("ttl_seconds", 3600)),
    )
    return {"result": issued, "metadata": profile_compute(start, algorithm="RBAC_Issue_Token")}

  @staticmethod
  def run_cases_list(data=None):
    start = time.perf_counter()
    from backend.python.compute.security.case_store import EncryptedCaseStore
    store = EncryptedCaseStore()
    ctx = data if isinstance(data, dict) else {}
    actor_id = str(ctx.get("_actor_id") or "local-loopback-dev")
    actor_role = str(ctx.get("_actor_role") or "researcher")
    scopes = ctx.get("_case_scopes") if "_case_scopes" in ctx else ["*"]
    cases = store.list_cases(actor_id=actor_id, actor_role=actor_role, allowed_scopes=scopes)
    return {"result": {"cases": cases, "count": len(cases)}, "metadata": profile_compute(start, algorithm="Encrypted_Case_List")}

  @staticmethod
  def run_cases_save(data):
    start = time.perf_counter()
    from backend.python.compute.security.case_store import EncryptedCaseStore
    store = EncryptedCaseStore()
    raw_obj = data.get("patient") or data.get("case") or data
    case_obj = {k: v for k, v in raw_obj.items() if not str(k).startswith("_")} if isinstance(raw_obj, dict) else raw_obj
    cid = str((case_obj or {}).get("id") or "").strip() if isinstance(case_obj, dict) else ""
    scopes = data.get("_case_scopes")
    if scopes is not None and "*" not in scopes and cid not in scopes:
      raise PermissionError(f"Principal is not scoped to save case '{cid}'.")
    actor_id = str(data.get("_actor_id") or "local-loopback-dev")
    actor_role = str(data.get("_actor_role") or "researcher")
    saved = store.save_case(case_obj, actor_id=actor_id, actor_role=actor_role)
    return {"result": saved, "metadata": profile_compute(start, algorithm="Encrypted_Case_Save")}

  @staticmethod
  def run_cases_get(data):
    start = time.perf_counter()
    from backend.python.compute.security.case_store import EncryptedCaseStore
    store = EncryptedCaseStore()
    cid = str(data.get("id") or data.get("case_id") or "").strip()
    scopes = data.get("_case_scopes")
    if scopes is not None and "*" not in scopes and cid not in scopes:
      raise PermissionError(f"Principal is not scoped to read case '{cid}'.")
    actor_id = str(data.get("_actor_id") or "local-loopback-dev")
    actor_role = str(data.get("_actor_role") or "researcher")
    found = store.get_case(cid, actor_id=actor_id, actor_role=actor_role)
    if found is None:
      raise ValueError(f"Case '{cid}' not found in encrypted store.")
    return {"result": found, "patient": found, "metadata": profile_compute(start, algorithm="Encrypted_Case_Read")}

  @staticmethod
  def run_cases_delete(data):
    start = time.perf_counter()
    from backend.python.compute.security.case_store import EncryptedCaseStore
    store = EncryptedCaseStore()
    cid = str(data.get("id") or data.get("case_id") or "").strip()
    scopes = data.get("_case_scopes")
    if scopes is not None and "*" not in scopes and cid not in scopes:
      raise PermissionError(f"Principal is not scoped to delete case '{cid}'.")
    actor_id = str(data.get("_actor_id") or "local-loopback-dev")
    actor_role = str(data.get("_actor_role") or "admin")
    deleted = store.delete_case(cid, actor_id=actor_id, actor_role=actor_role, reason=str(data.get("reason") or "user_delete"))
    return {"result": deleted, "metadata": profile_compute(start, algorithm="Encrypted_Case_Delete")}

  # =========================================================================
  # Live ClinicalTrials.gov v2 Operational Endpoints
  # =========================================================================

  @staticmethod
  def run_trials_live_version():
    start = time.perf_counter()
    from backend.python.compute.trials.live_connector import ClinicalTrialsGovClient, ProtocolVersionStore
    client = ClinicalTrialsGovClient(timeout_sec=8.0, max_retries=2)
    store = ProtocolVersionStore()
    try:
      remote = client.get_version()
      online = True
    except Exception as exc:
      remote = {"error": str(exc), "apiVersion": "", "dataTimestamp": ""}
      online = False
    return {
      "result": {
        "online": online,
        "remote": remote,
        "local_store": store.get_sync_state(),
      },
      "metadata": profile_compute(start, algorithm="ClinicalTrials_Live_Version"),
    }

  @staticmethod
  def run_trials_live_status():
    start = time.perf_counter()
    from backend.python.compute.trials.live_connector import ProtocolVersionStore
    store = ProtocolVersionStore()
    return {
      "result": store.get_sync_state(),
      "metadata": profile_compute(start, algorithm="ClinicalTrials_Live_Status"),
    }

  @staticmethod
  def run_trials_live_protocol(nct_id):
    start = time.perf_counter()
    from backend.python.compute.trials.live_connector import ProtocolVersionStore
    store = ProtocolVersionStore()
    clean_id = str(nct_id or "").strip().upper()
    proto = store.get_protocol(clean_id)
    if proto is None:
      raise ValueError(f"Protocol '{clean_id}' not found in live operational registry.")
    return {
      "result": {
        "protocol": proto,
        "version_history": store.get_protocol_history(clean_id),
        "criteria": store.get_criteria(clean_id),
      },
      "metadata": profile_compute(start, algorithm="ClinicalTrials_Live_Protocol"),
    }

  @staticmethod
  def run_trials_live_sync(data):
    start = time.perf_counter()
    from backend.python.compute.trials.live_connector import TrialSyncService
    svc = TrialSyncService()
    res = svc.sync(
      condition=str(data.get("condition") or ""),
      term=str(data.get("term") or ""),
      nct_ids=data.get("nct_ids"),
      overall_status=data.get("overall_status"),
      page_size=int(data.get("page_size", 25)),
      max_pages=int(data.get("max_pages", 1)),
      force=bool(data.get("force", False)),
    )
    return {"result": res, "metadata": profile_compute(start, algorithm="ClinicalTrials_Live_Sync")}

  @staticmethod
  def run_trials_live_search(data):
    start = time.perf_counter()
    from backend.python.compute.trials.hybrid_retriever import TrialSearchService
    from backend.python.compute.trials.live_intelligence import LiveClinicalTrialsIntelligence
    engine = LiveClinicalTrialsIntelligence()
    sync_info = engine.ensure_populated(data.get("query") or data.get("patient") or data, sync_live=bool(data.get("sync_live", False)))
    protocols = engine.store.list_protocols(limit=500)
    res = TrialSearchService.search(
      protocols,
      data.get("query") or data.get("patient") or data.get("query_text") or "",
      filters=data.get("filters"),
      top_k=int(data.get("top_k", 20)),
      mode=str(data.get("mode", "hybrid_rerank")),
    )
    res["sync_info"] = sync_info
    return {"result": res, "metadata": profile_compute(start, algorithm="ClinicalTrials_Live_Hybrid_Search")}

  @staticmethod
  def run_trials_live_match(data):
    start = time.perf_counter()
    from backend.python.compute.trials.live_intelligence import LiveClinicalTrialsIntelligence
    patient_raw = data.get("patient") if isinstance(data.get("patient"), dict) else data
    engine = LiveClinicalTrialsIntelligence()
    res = engine.match_patient_live(
      patient_raw,
      filters=data.get("filters"),
      top_k_retrieve=int(data.get("top_k_retrieve", 25)),
      top_k_shortlist=int(data.get("top_k_shortlist", 10)),
      sync_live=bool(data.get("sync_live", False) or data.get("queryOnline", False)),
      retrieval_mode=str(data.get("retrieval_mode", "hybrid_rerank")),
    )
    return {"result": res, "metadata": profile_compute(start, algorithm="ClinicalTrials_Live_TriState_Match")}

  @staticmethod
  def run_mosaic_status():
    start = time.perf_counter()
    from backend.python.compute.mosaic.pathology_comparator import PATHOLOGY_FOUNDATION_CATALOG
    from backend.python.compute.mosaic.immune_concepts import IMMUNE_CONCEPT_NAMES
    return {
      "result": {
        "methodology": "MOSAIC (Multimodal Oncology State, Adaptive Intervention & Causal Intelligence)",
        "project": "PERSEPHONE",
        "three_graphs": ["PatientStateGraph", "BiologicalEvidenceGraph", "MosaicExecutionDAG"],
        "immune_concepts_count": len(IMMUNE_CONCEPT_NAMES),
        "pathology_catalog": PATHOLOGY_FOUNDATION_CATALOG,
        "cellular_models": {
          "status": "BENCHMARKED_EXPERIMENTAL_ONLY",
          "epistemic_class": "EXPERIMENTAL_CANCER_MODEL",
          "clinical_translation_allowed": False,
          "models": ["Zo1SingleCellOperator", "Ridge-ChemMoA", "google/cellgemma-e4b", "AdaptiveCellularResponseRouter"],
          "results_report": "research/evidence_extensions/cellular_benchmark/CELLULAR_RESPONSE_BENCHMARK_REPORT.md",
        },
        "mosaic_v2_report": "research/evidence_extensions/mosaic_v2/MOSAIC_V2_CORRECTED_REPORT.md",
      },
      "metadata": profile_compute(start, algorithm="MOSAIC_Status"),
    }

  @staticmethod
  def run_mosaic_evaluate(data):
    start = time.perf_counter()
    from backend.python.compute.mosaic.pipeline import MosaicOrchestrator
    patient = data.get("patient") if isinstance(data.get("patient"), dict) else data
    res = MosaicOrchestrator.run(
      patient,
      strict_scientific_mode=bool(data.get("strict_scientific_mode", False)),
      drug=data.get("drug") or data.get("proposedDrug"),
    )
    return {"result": res, "metadata": profile_compute(start, algorithm="MOSAIC_EndToEnd_Pipeline")}





