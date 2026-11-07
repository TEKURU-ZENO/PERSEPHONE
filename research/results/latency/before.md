# Latency: before

- **Run (UTC):** `2026-11-07T06:58:06.408882+00:00`
- **Where:** one laptop, in-process, so web server time is not included
- **First call:** a fresh process, so it includes loading models and data

| Request | First call | p50 after | p95 after | Calls |
| :--- | :--- | :--- | :--- | :--- |
| os_pipeline | 127 ms | 6.7 ms | 13.6 ms | 20 |
| safety_rules | 0 ms | 0.0 ms | 0.0 ms | 50 |
| cancer_specialist_score | 645 ms | 58.6 ms | 67.5 ms | 10 |
| psa_simulation | 57 ms | 9.5 ms | 12.5 ms | 10 |

## evidence_pipeline_no_model, cold cache

Whole run: p50 15890 ms, p95 37051 ms, over 10 cases.

| Step | p50 | p95 |
| :--- | :--- | :--- |
| intake | 0.0 ms | 0.0 ms |
| normalize_variants | 0.4 ms | 5.0 ms |
| structured_lookup | 8789.7 ms | 23990.4 ms |
| literature_search | 4473.8 ms | 11648.3 ms |
| sufficiency_check | 2964.4 ms | 8211.2 ms |
| rank_evidence | 21.9 ms | 45.1 ms |
| generate | 0.1 ms | 0.1 ms |

## evidence_pipeline_no_model, warm cache

Whole run: p50 147 ms, p95 250 ms, over 10 cases.

| Step | p50 | p95 |
| :--- | :--- | :--- |
| intake | 0.0 ms | 0.0 ms |
| normalize_variants | 0.2 ms | 0.3 ms |
| structured_lookup | 75.2 ms | 117.9 ms |
| literature_search | 23.4 ms | 64.3 ms |
| sufficiency_check | 38.4 ms | 84.1 ms |
| rank_evidence | 16.7 ms | 29.6 ms |
| generate | 0.0 ms | 0.1 ms |

## evidence_pipeline_with_model, warm cache

Whole run: p50 12400 ms, p95 24523 ms, over 5 cases.

| Step | p50 | p95 |
| :--- | :--- | :--- |
| intake | 0.0 ms | 0.0 ms |
| normalize_variants | 0.2 ms | 6.0 ms |
| structured_lookup | 138.2 ms | 1237.4 ms |
| literature_search | 42.7 ms | 112.0 ms |
| sufficiency_check | 40.0 ms | 67.1 ms |
| rank_evidence | 27.5 ms | 36.7 ms |
| generate | 11198.5 ms | 23227.2 ms |
| verify_claims | 1.9 ms | 12.1 ms |
| resistance_check | 40.8 ms | 104.5 ms |
| rule_gate | 2.3 ms | 8.7 ms |

Network and model times vary from run to run, so compare large differences only.
