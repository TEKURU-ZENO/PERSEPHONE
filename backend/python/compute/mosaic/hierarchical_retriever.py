"""
STAIR-Inspired Structure-Aware Document & Protocol Retriever (PERSEPHONE MOSAIC).

Uses document section hierarchies (document -> section -> subsection -> leaf clause) as explicit
retrieval signals alongside lexical BM25 and dense/TF-IDF matching for oncology guidelines,
FDA labels (Indications, Warnings, Drug Interactions), and live ClinicalTrials.gov protocols.

Never replaces live ClinicalTrials.gov API v2 fetches: provides structure-aware indexing and
traceable section breadcrumbs over retrieved protocol/label/guideline documents.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from backend.python.compute.trials.hybrid_retriever import BM25OkapiIndex


@dataclass(frozen=True)
class HierarchicalSectionNode:
    doc_id: str
    section_id: str
    section_path: str  # e.g. "NCT03785249 > Eligibility > Inclusion Criteria > Biomarker"
    section_type: str  # indication | warning | drug_interaction | inclusion | exclusion | arm | general
    depth: int
    text: str
    source_url: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _classify_section_type(heading: str) -> str:
    low = (heading or "").lower()
    if any(k in low for k in ("exclusion", "contraindicat", "exclude")):
        return "exclusion"
    if any(k in low for k in ("inclusion", "eligib", "biomarker", "indication")):
        return "inclusion"
    if any(k in low for k in ("interaction", "cyp", "concomitant")):
        return "drug_interaction"
    if any(k in low for k in ("warning", "adverse", "toxicity", "boxed")):
        return "warning"
    if any(k in low for k in ("arm", "intervention", "dosing", "dosage")):
        return "arm"
    return "general"


class HierarchicalDocumentRetriever:
    """
    Indexes structured markdown/text/FDA-label/ClinicalTrials.gov-v2 protocol documents as
    hierarchical section trees, boosting clauses whose parent section headers match query intent.
    """

    def __init__(self, nodes: Sequence[HierarchicalSectionNode]):
        self.nodes = list(nodes)
        self._full_texts = [f"{n.section_path}. {n.text}" for n in self.nodes]
        self._header_texts = [n.section_path for n in self.nodes]
        self._bm25_body = BM25OkapiIndex(self._full_texts) if self.nodes else None
        self._bm25_head = BM25OkapiIndex(self._header_texts) if self.nodes else None

    @classmethod
    def parse_markdown_document(
        cls,
        doc_id: str,
        markdown_text: str,
        *,
        source_url: Optional[str] = None,
    ) -> List[HierarchicalSectionNode]:
        stack: List[Tuple[int, str]] = [(0, doc_id)]
        buf: List[str] = []
        nodes: List[HierarchicalSectionNode] = []
        sec_idx = 0

        def _flush():
            nonlocal sec_idx
            body = "\n".join(buf).strip()
            if body:
                sec_idx += 1
                path = " > ".join(title for _, title in stack)
                nodes.append(HierarchicalSectionNode(
                    doc_id=doc_id,
                    section_id=f"{doc_id}:sec-{sec_idx:03d}",
                    section_path=path,
                    section_type=_classify_section_type(path),
                    depth=max(1, len(stack) - 1),
                    text=body,
                    source_url=source_url,
                ))
            buf.clear()

        for line in (markdown_text or "").splitlines():
            m = re.match(r"^(#{1,4})\s+(.+)$", line.strip())
            if m:
                _flush()
                lvl = len(m.group(1))
                title = m.group(2).strip()
                while stack and stack[-1][0] >= lvl:
                    stack.pop()
                stack.append((lvl, title))
            else:
                buf.append(line)
        _flush()
        return nodes

    @classmethod
    def from_live_protocol(cls, protocol: Dict[str, Any]) -> List[HierarchicalSectionNode]:
        nct = str(protocol.get("nct_id") or "UNKNOWN")
        url = str(protocol.get("source_url") or f"https://clinicaltrials.gov/study/{nct}")
        nodes: List[HierarchicalSectionNode] = []
        title = str(protocol.get("official_title") or protocol.get("brief_title") or "")
        conds = ", ".join(protocol.get("conditions") or [])
        nodes.append(HierarchicalSectionNode(
            doc_id=nct,
            section_id=f"{nct}:summary",
            section_path=f"{nct} > Protocol Overview > Conditions",
            section_type="inclusion",
            depth=2,
            text=f"{title}. Conditions: {conds}",
            source_url=url,
        ))
        ivs = ", ".join(iv.get("name", "") for iv in (protocol.get("interventions") or []) if iv.get("name"))
        if ivs:
            nodes.append(HierarchicalSectionNode(
                doc_id=nct,
                section_id=f"{nct}:arms",
                section_path=f"{nct} > Arms & Interventions > Drugs",
                section_type="arm",
                depth=2,
                text=f"Interventions: {ivs}",
                source_url=url,
            ))
        elig = protocol.get("eligibility") or {}
        for idx, c in enumerate(elig.get("inclusion_criteria") or [], 1):
            txt = str(c.get("text") or "").strip()
            if txt:
                cid = str(c.get("criterion_id") or f"INC-{idx:02d}")
                nodes.append(HierarchicalSectionNode(
                    doc_id=nct,
                    section_id=f"{nct}:{cid}",
                    section_path=f"{nct} > Eligibility Criteria > Inclusion Criteria > {cid}",
                    section_type="inclusion",
                    depth=3,
                    text=txt,
                    source_url=url,
                ))
        for idx, c in enumerate(elig.get("exclusion_criteria") or [], 1):
            txt = str(c.get("text") or "").strip()
            if txt:
                cid = str(c.get("criterion_id") or f"EXC-{idx:02d}")
                nodes.append(HierarchicalSectionNode(
                    doc_id=nct,
                    section_id=f"{nct}:{cid}",
                    section_path=f"{nct} > Eligibility Criteria > Exclusion Criteria > {cid}",
                    section_type="exclusion",
                    depth=3,
                    text=txt,
                    source_url=url,
                ))
        return nodes

    @classmethod
    def from_protocols(cls, protocols: Sequence[Dict[str, Any]]) -> "HierarchicalDocumentRetriever":
        all_nodes: List[HierarchicalSectionNode] = []
        for p in protocols:
            all_nodes.extend(cls.from_live_protocol(p))
        return cls(all_nodes)

    def query(
        self,
        query_text: str,
        *,
        top_k: int = 8,
        preferred_section_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        if not self.nodes or self._bm25_body is None or self._bm25_head is None:
            return []

        bm_body = self._bm25_body.score_all(query_text)
        bm_head = self._bm25_head.score_all(query_text)

        vec = TfidfVectorizer(ngram_range=(1, 2), lowercase=True, max_features=4096)
        mat = vec.fit_transform([query_text] + self._full_texts)
        cos = np.asarray((mat[1:] @ mat[0].T).toarray()).ravel().astype(np.float64)

        b_norm = bm_body / max(1e-9, float(np.max(bm_body))) if np.max(bm_body) > 0 else bm_body
        h_norm = bm_head / max(1e-9, float(np.max(bm_head))) if np.max(bm_head) > 0 else bm_head
        c_norm = cos / max(1e-9, float(np.max(cos))) if np.max(cos) > 0 else cos

        scores = 0.55 * b_norm + 0.20 * h_norm + 0.25 * c_norm
        if preferred_section_type:
            for i, n in enumerate(self.nodes):
                if n.section_type == preferred_section_type:
                    scores[i] += 0.15

        order = np.argsort(-scores, kind="mergesort")[: int(top_k)]
        return [
            {
                **self.nodes[int(i)].to_dict(),
                "score": round(float(scores[int(i)]), 4),
            }
            for i in order
        ]
