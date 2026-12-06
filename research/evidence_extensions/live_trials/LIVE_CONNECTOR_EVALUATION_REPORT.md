# Live ClinicalTrials.gov Connector & Hybrid Retrieval Evaluation Report

- **Scope & Isolation Guarantee:** This evaluation tests PERSEPHONE's live operational ClinicalTrials.gov REST API v2 connector on freshly retrieved protocols, completely separate from the frozen BM-13 research corpus (`research/evidence_extensions/bm13_trials/frozen_protocols.json`, SHA-256 verified untouched).
- **ClinicalTrials.gov API Version:** `2.0.5` | **Source `dataTimestamp`:** `2026-12-04T10:00:05`
- **Freshly Synced Oncology Protocols Evaluated:** `72`

## 1. Retrieval Comparison (`Recall@10`, `Recall@25`, `NDCG@10`)

| Retrieval Mode | Exact Target `Recall@10` | Exact Target `Recall@25` | Condition `Precision@10` | `NDCG@10` | Semantic / Reranker Backends |
|---|---:|---:|---:|---:|---|
| `bm25` | `0.8827` | `1.0000` | `0.9250` | `0.9278` | `disabled` / `disabled` |
| `semantic` | `0.8589` | `1.0000` | `0.9750` | `0.8835` | `sentence-transformers:sentence-transformers/all-MiniLM-L6-v2` / `disabled` |
| `hybrid_rrf` | `0.8566` | `1.0000` | `0.9625` | `0.8970` | `sentence-transformers:sentence-transformers/all-MiniLM-L6-v2` / `disabled` |
| `hybrid_rerank` | `0.8923` | `1.0000` | `0.9875` | `0.9346` | `sentence-transformers:sentence-transformers/all-MiniLM-L6-v2` / `cross-encoder:BAAI/bge-reranker-base` |

## 2. Protocol Freshness, Normalization, Safety Gate & Provenance

- **Idempotent Timestamp Check (`DATA_TIMESTAMP_UNCHANGED` skip):** `True`
- **Protocol Mutation Retention (`live_protocol_versions` append-only):** `True`
- **Structured Criteria Extraction Yield:** `72/72` (`23.76` mean criteria/protocol)
- **Structured Tri-State Criterion Safety Macro-F1:** `1.0000` (`SUPPORTED`, `VIOLATED`, `UNKNOWN`)
- **Incomplete-Record Silent False-Eligible Rate:** `0/80` (`0.00%`)
- **100% Provenance (`sha256:` + ClinicalTrials.gov URL) & `human_review_required`:** `True`

