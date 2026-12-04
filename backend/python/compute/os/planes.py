"""
Five Planes Architecture Registry for PERSEPHONE OS v2.0.
Maps all 20 Council agents and their backing compute modules to the 5 intelligence planes,
and formalizes dependency, data-quality, model-dependency, idempotency, and failure-behavior
contracts for the dynamic DAG scheduler.
"""
from typing import Dict, List, Any, Optional
from enum import Enum
from dataclasses import dataclass, field


class PlaneType(str, Enum):
    PATIENT = "PATIENT"
    SCIENTIFIC = "SCIENTIFIC"
    CLINICAL = "CLINICAL"
    EVIDENCE = "EVIDENCE"
    GOVERNANCE = "GOVERNANCE"

    # Aliases for backwards compatibility
    PATIENT_INTELLIGENCE = "PATIENT"
    SCIENTIFIC_INTELLIGENCE = "SCIENTIFIC"
    CLINICAL_INTELLIGENCE = "CLINICAL"
    EVIDENCE_INTELLIGENCE = "EVIDENCE"


@dataclass
class AgentSpec:
    agent_id: str
    name: str
    plane: PlaneType
    requires: List[str] = field(default_factory=list)
    optional_inputs: List[str] = field(default_factory=list)
    publishes: List[str] = field(default_factory=list)
    quality_requirements: List[str] = field(default_factory=lambda: ["cancer_type"])
    model_dependencies: List[str] = field(default_factory=lambda: ["deterministic"])
    failure_behavior: str = "ABSTAIN_GOVERNANCE"
    idempotent: bool = True
    critical: bool = True
    description: str = ""


class PlaneRegistry:
    """
    Central registry defining the 5 Planes, their 20 member agents, and full DAG contracts.
    """

    AGENT_SPECS = [
        # Conductor (Governance Plane — 1 of 6)
        AgentSpec(
            agent_id="orchestrator",
            name="Chief Orchestrator Agent",
            plane=PlaneType.GOVERNANCE,
            requires=[],
            optional_inputs=["patient_twin"],
            publishes=["ORCHESTRATION_INITIALIZED"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="HALT_DOWNSTREAM",
            idempotent=True,
            critical=True,
            description="Case partitioning, provenance initialization, and blackboard synchronization",
        ),
        # Plane 1: Patient Intelligence (4 agents)
        AgentSpec(
            agent_id="patient_twin",
            name="Patient Twin Agent",
            plane=PlaneType.PATIENT,
            requires=["patient_twin", "ORCHESTRATION_INITIALIZED"],
            optional_inputs=[],
            publishes=["PATIENT_TWIN_VALIDATED"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="HALT_DOWNSTREAM",
            idempotent=True,
            critical=True,
            description="Demographics, provenance verification, missingness audit, and variant harmonization",
        ),
        AgentSpec(
            agent_id="genomics",
            name="Genomics Agent",
            plane=PlaneType.PATIENT,
            requires=["patient_twin", "PATIENT_TWIN_VALIDATED"],
            optional_inputs=[],
            publishes=["BIOMARKER_TIER", "TMB", "HRD_SCORE"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="Somatic/germline variant annotation, COSMIC v3.4 signatures, and oncogenicity classification",
        ),
        AgentSpec(
            agent_id="pharmacology",
            name="Pharmacology Agent",
            plane=PlaneType.PATIENT,
            requires=["patient_twin", "PATIENT_TWIN_VALIDATED", "BIOMARKER_TIER"],
            optional_inputs=[],
            publishes=["DRUG_SENSITIVITY_SCORES"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="Drug-gene actionability, empirical GDSC2 reference lookup, and resistance mapping",
        ),
        AgentSpec(
            agent_id="longitudinal",
            name="Longitudinal Clinical Monitoring Agent",
            plane=PlaneType.PATIENT,
            requires=["patient_twin", "PATIENT_TWIN_VALIDATED"],
            optional_inputs=[],
            publishes=["LONGITUDINAL_STATE", "TUMOR_VELOCITY"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="CONTAIN_OPTIONAL",
            idempotent=True,
            critical=False,
            description="Serial biomarker kinetics, RECIST 1.1 burden tracking, and clinical escalation alerts",
        ),
        # Plane 2: Scientific Intelligence (1 agent)
        AgentSpec(
            agent_id="simulation",
            name="Simulation Agent",
            plane=PlaneType.SCIENTIFIC,
            requires=["patient_twin", "PATIENT_TWIN_VALIDATED"],
            optional_inputs=["LONGITUDINAL_STATE"],
            publishes=["SIMULATION_RESULTS", "TTP_DAYS"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="Calibrated longitudinal modelling and sandbox Lotka-Volterra ODE projection",
        ),
        # Plane 3: Clinical Intelligence (4 agents)
        AgentSpec(
            agent_id="optimization",
            name="Optimization Agent",
            plane=PlaneType.CLINICAL,
            requires=["SIMULATION_RESULTS"],
            optional_inputs=[],
            publishes=["OPTIMIZED_POLICY"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="CONTAIN_OPTIONAL",
            idempotent=True,
            critical=False,
            description="Sandbox-only reinforcement learning (Actor-Critic/DQN) adaptive dosing exploration",
        ),
        AgentSpec(
            agent_id="trials",
            name="Clinical Trials Agent",
            plane=PlaneType.CLINICAL,
            requires=["patient_twin", "DRUG_SENSITIVITY_SCORES"],
            optional_inputs=["BIOMARKER_TIER"],
            publishes=["TOP_TRIAL", "TRIAL_ELIGIBILITY"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="CONTAIN_OPTIONAL",
            idempotent=True,
            critical=False,
            description="Verified ClinicalTrials.gov protocol retrieval and criterion-level eligibility matching",
        ),
        AgentSpec(
            agent_id="response",
            name="Response Intelligence Agent",
            plane=PlaneType.CLINICAL,
            requires=["DRUG_SENSITIVITY_SCORES"],
            optional_inputs=["BIOMARKER_TIER", "LONGITUDINAL_STATE"],
            publishes=["PREDICTED_ORR", "PREDICTED_PFS_DAYS", "COMPOSITE_BIOMARKER_SCORE"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="Validated outcome survival/response estimation and thresholded HRD/TMB/MSI biomarkers",
        ),
        AgentSpec(
            agent_id="counterfactual",
            name="Counterfactual Reasoning Agent",
            plane=PlaneType.CLINICAL,
            requires=["SIMULATION_RESULTS"],
            optional_inputs=[],
            publishes=["BEST_PERFORMING_SIMULATED_STRATEGY", "COUNTERFACTUAL_ARMS"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="CONTAIN_OPTIONAL",
            idempotent=True,
            critical=False,
            description="Sandbox parameter-perturbation scenario explorer (excluded from clinical claims)",
        ),
        # Plane 4: Evidence Intelligence (5 agents)
        AgentSpec(
            agent_id="kg",
            name="Knowledge Graph Agent",
            plane=PlaneType.EVIDENCE,
            requires=["patient_twin", "PATIENT_TWIN_VALIDATED"],
            optional_inputs=[],
            publishes=["PATHWAY_TRACES"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="Biomedical entity causal pathfinding across genes, pathways, drugs, and trials",
        ),
        AgentSpec(
            agent_id="graph_rag",
            name="Graph-RAG Agent",
            plane=PlaneType.EVIDENCE,
            requires=["PATHWAY_TRACES"],
            optional_inputs=[],
            publishes=["RETRIEVED_CONTEXT_PACKS"],
            quality_requirements=["cancer_type"],
            model_dependencies=["llm_required"],
            failure_behavior="CONTAIN_OPTIONAL",
            idempotent=True,
            critical=False,
            description="Hybrid vector and graph retrieval augmentation",
        ),
        AgentSpec(
            agent_id="evidence",
            name="Evidence Agent",
            plane=PlaneType.EVIDENCE,
            requires=["PATHWAY_TRACES"],
            optional_inputs=["RETRIEVED_CONTEXT_PACKS"],
            publishes=["CLINICAL_CLAIMS"],
            quality_requirements=["cancer_type", "stage"],
            model_dependencies=["llm_required"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=False,
            critical=True,
            description="Retrieval-first CIViC/MOAlmanac/FDA/PubMed/NCT synthesis with quote and entailment checks",
        ),
        AgentSpec(
            agent_id="memory",
            name="Clinical Memory Agent",
            plane=PlaneType.EVIDENCE,
            requires=["patient_twin", "PATIENT_TWIN_VALIDATED"],
            optional_inputs=[],
            publishes=["MATCHED_COHORT_PROFILES"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="CONTAIN_OPTIONAL",
            idempotent=True,
            critical=False,
            description="Retrospective audit and cohort case memory indexing",
        ),
        AgentSpec(
            agent_id="research_intelligence",
            name="Research Intelligence Agent",
            plane=PlaneType.EVIDENCE,
            requires=["PATHWAY_TRACES"],
            optional_inputs=["CLINICAL_CLAIMS"],
            publishes=["EVIDENCE_GRAPH", "GUIDELINE_RECOMMENDATION", "MERKLE_ROOT_PROOF"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="Evidence graph assembly, contradiction detection, and SHA-256 citation lineage",
        ),
        # Plane 5: Governance & Decision Support (remaining 5 of 6 agents)
        AgentSpec(
            agent_id="safety",
            name="Safety Agent",
            plane=PlaneType.GOVERNANCE,
            requires=["patient_twin", "DRUG_SENSITIVITY_SCORES"],
            optional_inputs=[],
            publishes=["safety_audits"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="KDIGO renal, hepatic, hematologic, QTc, allergy, and CPIC pharmacogenomic safety evaluation",
        ),
        AgentSpec(
            agent_id="validation",
            name="Validation Agent",
            plane=PlaneType.GOVERNANCE,
            requires=["SIMULATION_RESULTS"],
            optional_inputs=["MATCHED_COHORT_PROFILES"],
            publishes=["validation_scorecard"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="Longitudinal goodness-of-fit and model applicability verification",
        ),
        AgentSpec(
            agent_id="governance",
            name="Governance & Clinical Abstention Agent",
            plane=PlaneType.GOVERNANCE,
            requires=["safety_audits", "validation_scorecard", "EVIDENCE_GRAPH"],
            optional_inputs=["CLINICAL_CLAIMS", "LONGITUDINAL_STATE"],
            publishes=["GOVERNANCE_DECISION"],
            quality_requirements=["cancer_type"],
            model_dependencies=["deterministic"],
            failure_behavior="ABSTAIN_GOVERNANCE",
            idempotent=True,
            critical=True,
            description="Authoritative clinical abstention gate synthesizing safety, evidence, discordance, and missingness",
        ),
        AgentSpec(
            agent_id="explainability",
            name="Explainability Agent",
            plane=PlaneType.GOVERNANCE,
            requires=["GOVERNANCE_DECISION"],
            optional_inputs=["EVIDENCE_GRAPH"],
            publishes=["EXPLAINABILITY_TREE"],
            quality_requirements=["cancer_type"],
            model_dependencies=["llm_required"],
            failure_behavior="CONTAIN_OPTIONAL",
            idempotent=False,
            critical=False,
            description="Traceable claim-to-source explanation of the governance decision",
        ),
        AgentSpec(
            agent_id="report",
            name="Clinical Report Agent",
            plane=PlaneType.GOVERNANCE,
            requires=["GOVERNANCE_DECISION"],
            optional_inputs=["EXPLAINABILITY_TREE"],
            publishes=["final_report"],
            quality_requirements=["cancer_type"],
            model_dependencies=["llm_required"],
            failure_behavior="CONTAIN_OPTIONAL",
            idempotent=False,
            critical=True,
            description="Final tumor board presentation brief bound to the authoritative GovernanceDecisionRecord",
        ),
    ]

    @classmethod
    def get_all_agents(cls) -> List[AgentSpec]:
        return list(cls.AGENT_SPECS)

    @classmethod
    def get_all_agent_specs(cls) -> Dict[str, AgentSpec]:
        return {a.agent_id: a for a in cls.AGENT_SPECS}

    @classmethod
    def get_agents_by_plane(cls, plane: PlaneType) -> List[AgentSpec]:
        target = plane.value if hasattr(plane, "value") else str(plane)
        return [a for a in cls.AGENT_SPECS if a.plane.value == target]

    @classmethod
    def get_agent_spec(cls, agent_id: str) -> Optional[AgentSpec]:
        for a in cls.AGENT_SPECS:
            if a.agent_id == agent_id:
                return a
        return None

    @classmethod
    def resolve_dependency_waves(cls, specs: Optional[List[AgentSpec]] = None) -> List[List[str]]:
        """
        Dynamically computes concurrent execution waves from `requires` and `publishes`
        using Kahn's topological sorting algorithm. Raises ValueError on cycles.
        """
        active_specs = list(specs) if specs is not None else list(cls.AGENT_SPECS)
        spec_map = {s.agent_id: s for s in active_specs}

        publishers_of: Dict[str, List[str]] = {}
        for s in active_specs:
            for pub in s.publishes:
                publishers_of.setdefault(pub, []).append(s.agent_id)

        deps: Dict[str, set] = {s.agent_id: set() for s in active_specs}
        for s in active_specs:
            for req in s.requires:
                for pub_agent in publishers_of.get(req, []):
                    if pub_agent != s.agent_id and pub_agent in spec_map:
                        deps[s.agent_id].add(pub_agent)

        remaining = [s.agent_id for s in active_specs]
        waves: List[List[str]] = []
        completed: set = set()

        while remaining:
            ready = [aid for aid in remaining if deps[aid].issubset(completed)]
            if not ready:
                raise ValueError(f"Cyclic dependency detected in PlaneRegistry DAG among: {remaining}")
            waves.append(ready)
            completed.update(ready)
            remaining = [aid for aid in remaining if aid not in completed]

        return waves

    @classmethod
    def get_execution_topology(cls) -> List[str]:
        """
        Returns all 20 agents in dynamically resolved topological order from DAG waves.
        """
        waves = cls.resolve_dependency_waves()
        return [aid for wave in waves for aid in wave]

    @classmethod
    def get_plane_telemetry_topology(cls) -> Dict[str, Any]:
        """Provides dynamic topology and resolved DAG waves for the OS Cockpit UI."""
        waves = cls.resolve_dependency_waves()
        wave_index_by_agent = {
            aid: idx for idx, wave in enumerate(waves) for aid in wave
        }
        topology = {}
        for plane in [PlaneType.PATIENT, PlaneType.SCIENTIFIC, PlaneType.CLINICAL, PlaneType.EVIDENCE, PlaneType.GOVERNANCE]:
            agents = cls.get_agents_by_plane(plane)
            topology[plane.value] = {
                "plane_name": plane.value.replace("_", " ").title(),
                "agent_count": len(agents),
                "agents": [
                    {
                        "agent_id": a.agent_id,
                        "name": a.name,
                        "requires": a.requires,
                        "optional_inputs": a.optional_inputs,
                        "publishes": a.publishes,
                        "quality_requirements": a.quality_requirements,
                        "model_dependencies": a.model_dependencies,
                        "failure_behavior": a.failure_behavior,
                        "idempotent": a.idempotent,
                        "critical": a.critical,
                        "dag_wave": wave_index_by_agent.get(a.agent_id, 0),
                    }
                    for a in agents
                ],
            }
        return topology
