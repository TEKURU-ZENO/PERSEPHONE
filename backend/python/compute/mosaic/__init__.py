"""
PERSEPHONE MOSAIC — Multimodal Oncology State, Adaptive Intervention & Causal Intelligence.

Architectural Separation:
1. PatientStateGraph: observed patient measurements, timestamps, missingness, and uncertainty.
2. BiologicalEvidenceGraph: external variant -> gene -> pathway -> drug -> guideline -> trial evidence.
3. MosaicExecutionDAG: dependency-ordered execution stages emitting typed, auditable StageResults.
4. Specialist & Mechanistic Modules:
   - BayesianStateEstimator (longitudinal tumour state + Fisher identifiability abstention)
   - CausalTreatmentEffectEstimator (Target-Trial Emulation + cross-fitted AIPW + positivity/E-value)
   - ImmuneConceptBottleneck (44 biological & host concepts)
   - Pathology & Perturbation (Zo-1 retrieval-rescale) & Hierarchical (STAIR) Modules.
"""
from backend.python.compute.mosaic.graphs import (
    BiologicalEvidenceGraph,
    MosaicExecutionDAG,
    ObservedPatientNode,
    PatientStateGraph,
    StageResult,
)
from backend.python.compute.mosaic.causal_estimator import (
    CausalTreatmentEffectEstimator,
    TargetTrialProtocol,
)
from backend.python.compute.mosaic.hierarchical_retriever import (
    HierarchicalDocumentRetriever,
    HierarchicalSectionNode,
)
from backend.python.compute.mosaic.immune_concepts import (
    IMMUNE_CONCEPT_NAMES,
    ImmuneConceptBottleneck,
)
from backend.python.compute.mosaic.pathology_comparator import (
    PATHOLOGY_FOUNDATION_CATALOG,
    compute_hierarchical_bm11_summary,
    evaluate_matched_brca_multimodal_fusion,
)
from backend.python.compute.mosaic.perturbation_comparator import (
    GDSC2AssayRetrievalBaseline,
    Zo1PerturbationComparator,
    Zo1SingleCellOperator,
)
from backend.python.compute.mosaic.cellular_router import AdaptiveCellularResponseRouter
from backend.python.compute.mosaic.pipeline import MosaicOrchestrator
from backend.python.compute.mosaic.state_estimator import BayesianStateEstimator

__all__ = [
    "AdaptiveCellularResponseRouter",
    "BayesianStateEstimator",
    "BiologicalEvidenceGraph",
    "CausalTreatmentEffectEstimator",
    "GDSC2AssayRetrievalBaseline",
    "HierarchicalDocumentRetriever",
    "HierarchicalSectionNode",
    "IMMUNE_CONCEPT_NAMES",
    "ImmuneConceptBottleneck",
    "MosaicExecutionDAG",
    "MosaicOrchestrator",
    "ObservedPatientNode",
    "PATHOLOGY_FOUNDATION_CATALOG",
    "PatientStateGraph",
    "StageResult",
    "TargetTrialProtocol",
    "Zo1PerturbationComparator",
    "Zo1SingleCellOperator",
    "compute_hierarchical_bm11_summary",
    "evaluate_matched_brca_multimodal_fusion",
]
