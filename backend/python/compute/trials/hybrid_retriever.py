"""
Hybrid Clinical Trial Search & Retrieval Service (`TrialSearchService`) for PERSEPHONE:
Stage 1A: Exact Lexical Retrieval (`BM25 Okapi`, preserving alleles like KRAS G12C & EGFR L858R)
Stage 1B: Dense Semantic Retrieval (`sentence-transformers/all-MiniLM-L6-v2` when locally cached,
          with deterministic character/word TF-IDF cosine fallback in lightweight CI containers)
Stage 2:  Reciprocal Rank Fusion (`RRF`, k=60) over structured-filtered candidate pools
Stage 3:  Cross-Encoder Reranking (`BAAI/bge-reranker-base` when locally cached, else exact
          allele + condition cross-term scoring) on top 50–100 fused candidates.

Chroma vector storage is kept strictly optional — `ProtocolVersionStore` remains the sole
authoritative source of protocol truth.
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import logging
import math
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

logger = logging.getLogger("PERSEPHONE.Trials.HybridRetriever")

BI_ENCODER_MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
BI_ENCODER_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
CROSS_ENCODER_MODEL_ID = "BAAI/bge-reranker-base"
CROSS_ENCODER_REVISION = "2cfc18c9415c912f9d8155881c133215df768a70"

TOKEN_RE = re.compile(r"[a-zA-Z0-9\+\-_:]{2,}")


def tokenize_clinical_text(text: str) -> List[str]:
    """
    Clinical tokenizer that preserves fused biomarker+allele tokens (e.g. `KRAS G12C` -> `kras`, `g12c`, `kras_g12c`).
    """
    raw_tokens = [m.group(0).lower() for m in TOKEN_RE.finditer(text or "")]
    out = list(raw_tokens)
    for i in range(len(raw_tokens) - 1):
        if raw_tokens[i] in {"egfr", "kras", "braf", "alk", "ros1", "ret", "brca1", "brca2", "pik3ca", "met", "erbb2", "her2", "tp53"}:
            out.append(f"{raw_tokens[i]}_{raw_tokens[i + 1]}")
    return out


class BM25OkapiIndex:
    """Zero-external-dependency Okapi BM25 retriever tailored for oncology trials & criteria."""

    def __init__(self, documents: Sequence[str], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.n_docs = len(documents)
        self.doc_tokens = [tokenize_clinical_text(doc) for doc in documents]
        self.doc_lens = [len(toks) for toks in self.doc_tokens]
        self.avgdl = (sum(self.doc_lens) / self.n_docs) if self.n_docs > 0 else 1.0
        self.doc_freqs: List[Counter] = [Counter(toks) for toks in self.doc_tokens]
        df: Counter = Counter()
        for fc in self.doc_freqs:
            for tok in fc:
                df[tok] += 1
        self.idf: Dict[str, float] = {
            tok: math.log(1.0 + (self.n_docs - freq + 0.5) / (freq + 0.5))
            for tok, freq in df.items()
        }

    def score_all(self, query: str) -> np.ndarray:
        q_tokens = tokenize_clinical_text(query)
        scores = np.zeros(self.n_docs, dtype=np.float64)
        if not q_tokens or self.n_docs == 0:
            return scores
        for i, fc in enumerate(self.doc_freqs):
            dl = self.doc_lens[i]
            norm_len = 1.0 - self.b + self.b * (dl / max(1.0, self.avgdl))
            s = 0.0
            for qt in q_tokens:
                tf = fc.get(qt, 0)
                if tf > 0:
                    idf = self.idf.get(qt, 0.0)
                    s += idf * (tf * (self.k1 + 1.0)) / (tf + self.k1 * norm_len)
            scores[i] = s
        return scores


def _find_cached_hf_snapshot(model_id: str, expected_revision: Optional[str] = None) -> Optional[Path]:
    slug = f"models--{model_id.replace('/', '--')}"
    roots = [
        Path(os.path.expanduser("~")) / ".cache" / "huggingface" / "hub",
        Path(os.getenv("HF_HOME", "")) / "hub" if os.getenv("HF_HOME") else None,
        Path(os.getenv("HF_HOME", "")) if os.getenv("HF_HOME") else None,
    ]
    for r in roots:
        if r is None:
            continue
        snaps = r / slug / "snapshots"
        if snaps.is_dir():
            if expected_revision:
                pinned = snaps / expected_revision
                if pinned.is_dir():
                    return pinned
                continue
            children = sorted(c for c in snaps.iterdir() if c.is_dir())
            if children:
                return children[0]
    return None


@lru_cache(maxsize=1)
def _load_local_bi_encoder():
    snap = _find_cached_hf_snapshot(BI_ENCODER_MODEL_ID, BI_ENCODER_REVISION)
    if snap is None:
        return None
    try:
        from sentence_transformers import SentenceTransformer

        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        return SentenceTransformer(str(snap), local_files_only=True)
    except Exception as exc:
        logger.info(f"Bi-encoder unavailable ({exc}); using deterministic TF-IDF semantic fallback.")
        return None


@lru_cache(maxsize=1)
def _load_local_cross_encoder():
    snap = _find_cached_hf_snapshot(CROSS_ENCODER_MODEL_ID, CROSS_ENCODER_REVISION)
    if snap is None:
        return None
    try:
        from sentence_transformers import CrossEncoder

        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        return CrossEncoder(str(snap), local_files_only=True)
    except Exception as exc:
        logger.info(f"Cross-encoder unavailable ({exc}); using structured cross-term reranker fallback.")
        return None


def reciprocal_rank_fusion(rank_lists: Sequence[Sequence[int]], k: int = 60) -> Dict[int, float]:
    """Combines multiple ranked index lists via `sum_r 1 / (k + rank_r(d))`."""
    fused: Dict[int, float] = {}
    for rlist in rank_lists:
        for rank_0, doc_idx in enumerate(rlist):
            fused[doc_idx] = fused.get(doc_idx, 0.0) + (1.0 / float(k + rank_0 + 1))
    return fused


class TrialSearchService:
    """
    Hybrid protocol retrieval engine operating over normalized ClinicalTrials.gov records:
    1. Structured metadata filtering (`condition`, `biomarker`, `intervention`, `phase`, `overall_status`, `country`, `city`)
    2. BM25 lexical scoring (over title, conditions, drugs, AND inclusion/exclusion criteria)
    3. SentenceTransformers bi-encoder (`all-MiniLM-L6-v2` with TF-IDF cosine fallback)
    4. Reciprocal Rank Fusion (`RRF`) -> top `50–100` candidates
    5. Optional Cross-Encoder reranking (`BAAI/bge-reranker-base` with deterministic fallback).
    """

    @staticmethod
    def build_protocol_search_document(proto: Dict[str, Any]) -> str:
        elig = proto.get("eligibility") or {}
        # Index ALL inclusion and exclusion criteria (never truncate late eligibility clauses)
        inc_items = elig.get("inclusion_criteria") or []
        exc_items = elig.get("exclusion_criteria") or []
        inc = " ".join(c.get("text", "") for c in inc_items if c.get("text"))
        exc = " ".join(c.get("text", "") for c in exc_items if c.get("text"))
        raw_fallback = "" if (inc or exc) else str(elig.get("raw_eligibility_text") or "")
        drugs = " ".join(iv.get("name", "") for iv in (proto.get("interventions") or []))
        conds = " ".join(proto.get("conditions") or [])
        return (
            f"{proto.get('nct_id', '')} {proto.get('official_title') or proto.get('brief_title', '')}. "
            f"Conditions: {conds}. Interventions: {drugs}. "
            f"Inclusion criteria: {inc}. Exclusion criteria: {exc}. {raw_fallback}".strip()
        )

    @staticmethod
    def build_criterion_passages(proto: Dict[str, Any]) -> List[Tuple[str, str]]:
        """Returns `(criterion_id, text)` across every normalized inclusion & exclusion clause."""
        elig = proto.get("eligibility") or {}
        out: List[Tuple[str, str]] = []
        for idx, c in enumerate(elig.get("inclusion_criteria") or [], 1):
            txt = str(c.get("text") or "").strip()
            if txt:
                out.append((str(c.get("criterion_id") or f"INC-{idx:02d}"), txt))
        for idx, c in enumerate(elig.get("exclusion_criteria") or [], 1):
            txt = str(c.get("text") or "").strip()
            if txt:
                out.append((str(c.get("criterion_id") or f"EXC-{idx:02d}"), txt))
        return out

    @staticmethod
    def build_patient_query_text(query_or_profile: Any) -> str:
        if isinstance(query_or_profile, str):
            return query_or_profile.strip()
        p = query_or_profile or {}
        parts = []
        if p.get("diagnosis") or p.get("cancer_type") or p.get("cancerType"):
            parts.append(str(p.get("diagnosis") or p.get("cancer_type") or p.get("cancerType")))
        if p.get("stage"):
            parts.append(str(p["stage"]))
        for v in p.get("variants") or []:
            if isinstance(v, dict):
                parts.append(f"{v.get('gene', '')} {v.get('alteration') or v.get('variant') or ''}".strip())
            else:
                parts.append(str(v))
        if p.get("microsatellite_status") or p.get("microsatelliteStatus"):
            parts.append(str(p.get("microsatellite_status") or p.get("microsatelliteStatus")))
        for pt in p.get("prior_therapies") or p.get("priorTherapies") or []:
            parts.append(f"prior {pt}")
        if p.get("query_text"):
            parts.append(str(p["query_text"]))
        return " ".join(x for x in parts if x).strip()

    @staticmethod
    def filter_protocols(
        protocols: Sequence[Dict[str, Any]],
        *,
        condition: str = "",
        biomarker: str = "",
        intervention: str = "",
        phase: str = "",
        overall_status: Optional[Sequence[str]] = None,
        country: str = "",
        city: str = "",
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        cond_l = condition.strip().lower()
        bm_l = biomarker.strip().lower()
        int_l = intervention.strip().lower()
        ph_l = phase.strip().lower()
        ctry_l = country.strip().lower()
        city_l = city.strip().lower()
        st_set = {s.strip().upper() for s in overall_status if s.strip()} if overall_status else None

        for p in protocols:
            if st_set and str(p.get("overall_status", "")).upper() not in st_set:
                continue
            if ph_l:
                phases_str = " ".join(p.get("phases") or []).lower()
                if ph_l not in phases_str and ph_l.replace(" ", "") not in phases_str.replace(" ", ""):
                    continue
            if cond_l:
                c_blob = (" ".join(p.get("conditions") or []) + " " + str(p.get("brief_title", ""))).lower()
                if cond_l not in c_blob:
                    continue
            if int_l:
                i_blob = " ".join(iv.get("name", "") for iv in (p.get("interventions") or [])).lower()
                if int_l not in i_blob:
                    continue
            if bm_l:
                elig_raw = ((p.get("eligibility") or {}).get("raw_eligibility_text") or "").lower()
                if bm_l not in elig_raw and bm_l not in str(p.get("brief_title", "")).lower():
                    continue
            if ctry_l or city_l:
                locs = p.get("locations") or []
                if locs:
                    loc_ok = any(
                        (not ctry_l or ctry_l in str(l.get("country", "")).lower())
                        and (not city_l or city_l in str(l.get("city", "")).lower())
                        for l in locs
                    )
                    if not loc_ok:
                        continue
            out.append(p)
        return out

    @classmethod
    def _semantic_scores(cls, query_text: str, docs: Sequence[str], *, use_dense_model: bool = True) -> Tuple[np.ndarray, str]:
        if not docs:
            return np.zeros((0,), dtype=np.float64), "empty"
        bi = _load_local_bi_encoder() if use_dense_model else None
        if bi is not None:
            q_emb = bi.encode([query_text], normalize_embeddings=True, show_progress_bar=False)[0]
            d_embs = bi.encode(list(docs), normalize_embeddings=True, batch_size=32, show_progress_bar=False)
            return np.asarray(d_embs @ q_emb, dtype=np.float64), f"sentence-transformers:{BI_ENCODER_MODEL_ID}"

        vec = TfidfVectorizer(ngram_range=(1, 2), lowercase=True, max_features=8192)
        mat = vec.fit_transform([query_text] + list(docs))
        qv = mat[0]
        dv = mat[1:]
        sims = np.asarray((dv @ qv.T).toarray()).ravel().astype(np.float64)
        return sims, "tfidf-bigram-fallback"

    @classmethod
    def _cross_encoder_scores(
        cls,
        query_text: str,
        candidate_docs: Sequence[str],
        *,
        use_cross_encoder: bool = True,
    ) -> Tuple[np.ndarray, str]:
        if not candidate_docs:
            return np.zeros((0,), dtype=np.float64), "empty"
        ce = _load_local_cross_encoder() if use_cross_encoder else None
        if ce is not None:
            pairs = [(query_text, d[:1800]) for d in candidate_docs]
            raw = ce.predict(pairs, show_progress_bar=False)
            return np.asarray(raw, dtype=np.float64), f"cross-encoder:{CROSS_ENCODER_MODEL_ID}"

        q_toks = set(tokenize_clinical_text(query_text))
        fallback_scores = np.zeros(len(candidate_docs), dtype=np.float64)
        for idx, doc in enumerate(candidate_docs):
            d_toks = set(tokenize_clinical_text(doc))
            fallback_scores[idx] = len(q_toks & d_toks) / max(1.0, float(len(q_toks)))
        return fallback_scores, "lexical-cross-term-fallback"

    @classmethod
    def search(
        cls,
        protocols: Sequence[Dict[str, Any]],
        query_or_profile: Any,
        *,
        filters: Optional[Dict[str, Any]] = None,
        top_k: int = 20,
        rerank_top_n: int = 50,
        mode: str = "hybrid_rerank",
        use_dense_model: bool = True,
        use_cross_encoder: bool = True,
    ) -> Dict[str, Any]:
        """
        Searches `protocols` using filtered BM25 + Semantic Bi-Encoder + RRF + Cross-Encoder reranking.
        Supported `mode`: `'bm25'`, `'semantic'`, `'hybrid_rrf'`, `'hybrid_rerank'`.
        """
        flt = filters or {}
        filtered = cls.filter_protocols(
            protocols,
            condition=flt.get("condition", ""),
            biomarker=flt.get("biomarker", ""),
            intervention=flt.get("intervention", ""),
            phase=flt.get("phase", ""),
            overall_status=flt.get("overall_status"),
            country=flt.get("country", ""),
            city=flt.get("city", ""),
        )
        # If strict geographic/condition filter leaves 0 records, fall back to status/unfiltered metadata pool cleanly
        filter_relaxed = False
        if not filtered and protocols and (flt.get("country") or flt.get("city")):
            filtered = cls.filter_protocols(
                protocols,
                condition=flt.get("condition", ""),
                biomarker=flt.get("biomarker", ""),
                intervention=flt.get("intervention", ""),
                phase=flt.get("phase", ""),
                overall_status=flt.get("overall_status"),
            )
            filter_relaxed = True

        if not filtered:
            return {
                "candidates": [],
                "total_after_filters": 0,
                "filter_relaxed": filter_relaxed,
                "retrieval_mode": mode,
                "semantic_backend": "none",
                "reranker_backend": "none",
                "semantic_fallback_used": False,
                "reranker_fallback_used": False,
                "semantic_revision": BI_ENCODER_REVISION if use_dense_model else None,
                "reranker_revision": CROSS_ENCODER_REVISION if use_cross_encoder else None,
            }

        query_text = cls.build_patient_query_text(query_or_profile) or "oncology clinical trial"
        docs = [cls.build_protocol_search_document(p) for p in filtered]

        # Score BOTH full-protocol documents AND individual criterion passages across all clauses
        bm25 = BM25OkapiIndex(docs)
        doc_bm25_scores = bm25.score_all(query_text)

        crit_texts: List[str] = []
        crit_proto_idx: List[int] = []
        for p_idx, p in enumerate(filtered):
            for _, c_txt in cls.build_criterion_passages(p):
                crit_texts.append(c_txt)
                crit_proto_idx.append(p_idx)
        crit_max_scores = np.zeros(len(docs), dtype=np.float64)
        if crit_texts:
            crit_bm25 = BM25OkapiIndex(crit_texts).score_all(query_text)
            for p_idx, c_sc in zip(crit_proto_idx, crit_bm25):
                if c_sc > crit_max_scores[p_idx]:
                    crit_max_scores[p_idx] = c_sc
        bm25_scores = doc_bm25_scores + 0.35 * crit_max_scores
        bm25_order = np.argsort(-bm25_scores, kind="mergesort").tolist()

        if mode == "bm25":
            chosen_order = bm25_order
            sem_scores = np.zeros(len(docs), dtype=np.float64)
            rrf_map = {i: float(bm25_scores[i]) for i in range(len(docs))}
            sem_backend, ce_backend = "disabled", "disabled"
            ce_scores_by_idx: Dict[int, float] = {}
        else:
            sem_scores, sem_backend = cls._semantic_scores(query_text, docs, use_dense_model=use_dense_model)
            sem_order = np.argsort(-sem_scores, kind="mergesort").tolist()
            if mode == "semantic":
                chosen_order = sem_order
                rrf_map = {i: float(sem_scores[i]) for i in range(len(docs))}
                ce_backend = "disabled"
                ce_scores_by_idx = {}
            else:
                rrf_map = reciprocal_rank_fusion([bm25_order, sem_order], k=60)
                rrf_order = sorted(range(len(docs)), key=lambda i: -rrf_map[i])
                if mode == "hybrid_rrf":
                    chosen_order = rrf_order
                    ce_backend = "disabled"
                    ce_scores_by_idx = {}
                else:
                    top_pool = rrf_order[: min(len(rrf_order), max(top_k, rerank_top_n))]
                    ce_raw, ce_backend = cls._cross_encoder_scores(
                        query_text, [docs[i] for i in top_pool], use_cross_encoder=use_cross_encoder
                    )
                    # Blend normalized RRF (preserving exact allele/condition lexical+semantic fusion) with cross-encoder
                    rrf_vals = np.array([rrf_map[i] for i in top_pool], dtype=np.float64)
                    rrf_norm = (rrf_vals - rrf_vals.min()) / max(1e-9, float(rrf_vals.max() - rrf_vals.min()))
                    ce_norm = (ce_raw - ce_raw.min()) / max(1e-9, float(ce_raw.max() - ce_raw.min()))
                    blended = {
                        idx_doc: float(0.65 * r_s + 0.35 * c_s)
                        for idx_doc, r_s, c_s in zip(top_pool, rrf_norm, ce_norm)
                    }
                    ce_scores_by_idx = {idx_doc: float(val) for idx_doc, val in zip(top_pool, ce_raw)}
                    ce_order_in_pool = sorted(top_pool, key=lambda i: (-blended[i], -rrf_map[i]))
                    remaining = [i for i in rrf_order if i not in set(top_pool)]
                    chosen_order = ce_order_in_pool + remaining

        candidates = []
        for rank_idx, doc_i in enumerate(chosen_order[: int(top_k)], 1):
            p = dict(filtered[doc_i])
            p["retrieval"] = {
                "rank": rank_idx,
                "bm25_score": round(float(bm25_scores[doc_i]), 4),
                "semantic_score": round(float(sem_scores[doc_i]), 4),
                "rrf_score": round(float(rrf_map[doc_i]), 6),
                "cross_encoder_score": round(ce_scores_by_idx[doc_i], 4) if doc_i in ce_scores_by_idx else None,
            }
            candidates.append(p)

        return {
            "candidates": candidates,
            "total_after_filters": len(filtered),
            "filter_relaxed": filter_relaxed,
            "retrieval_mode": mode,
            "query_text": query_text,
            "semantic_backend": sem_backend,
            "reranker_backend": ce_backend,
            "semantic_fallback_used": "fallback" in sem_backend,
            "reranker_fallback_used": "fallback" in ce_backend,
            "semantic_revision": BI_ENCODER_REVISION if "sentence-transformers:" in sem_backend else None,
            "reranker_revision": CROSS_ENCODER_REVISION if "cross-encoder:" in ce_backend else None,
            "all_criteria_indexed": True,
        }
