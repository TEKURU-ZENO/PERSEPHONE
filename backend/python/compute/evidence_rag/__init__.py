"""
backend/python/compute/evidence_rag

Evidence pipeline: a fixed DAG that retrieves real sources for a patient, lets a language model
answer only from them, checks every claim against the retrieved text, then applies the rule gate.
"""

from backend.python.compute.evidence_rag.pipeline import EvidencePipeline, select_provider

__all__ = ["EvidencePipeline", "select_provider"]
