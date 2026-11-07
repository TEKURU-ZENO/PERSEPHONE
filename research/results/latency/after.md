# Latency: after

- **Run (UTC):** `2026-11-07T07:12:22.148793+00:00`
- **Where:** one laptop, in-process, so web server time is not included
- **First call:** a fresh process, so it includes loading models and data

| Request | First call | p50 after | p95 after | Calls |
| :--- | :--- | :--- | :--- | :--- |
| os_pipeline | 118 ms | 5.4 ms | 7.8 ms | 20 |
| safety_rules | 0 ms | 0.0 ms | 0.0 ms | 50 |
| cancer_specialist_score | 490 ms | 60.4 ms | 66.8 ms | 10 |
| psa_simulation | 16 ms | 7.7 ms | 9.8 ms | 10 |

## evidence_pipeline_no_model, cold cache

Whole run: p50 8580 ms, p95 16380 ms, over 10 cases.

| Step | p50 | p95 |
| :--- | :--- | :--- |
| intake | 0.0 ms | 0.0 ms |
| normalize_variants | 0.3 ms | 5.7 ms |
| structured_lookup | 4838.7 ms | 14059.7 ms |
| literature_search | 3569.7 ms | 6989.0 ms |
| sufficiency_check | 3150.4 ms | 6433.2 ms |
| rank_evidence | 27.9 ms | 52.3 ms |
| generate | 0.1 ms | 0.1 ms |

## evidence_pipeline_no_model, warm cache

Whole run: p50 146 ms, p95 232 ms, over 10 cases.

| Step | p50 | p95 |
| :--- | :--- | :--- |
| intake | 0.0 ms | 0.0 ms |
| normalize_variants | 0.3 ms | 0.6 ms |
| structured_lookup | 82.0 ms | 137.3 ms |
| literature_search | 57.3 ms | 126.8 ms |
| sufficiency_check | 43.0 ms | 105.8 ms |
| rank_evidence | 23.7 ms | 40.0 ms |
| generate | 0.1 ms | 0.1 ms |

## evidence_pipeline_with_model, warm cache

Whole run: p50 11373 ms, p95 22133 ms, over 5 cases.

| Step | p50 | p95 |
| :--- | :--- | :--- |
| intake | 0.0 ms | 0.0 ms |
| normalize_variants | 0.2 ms | 12.0 ms |
| structured_lookup | 43.4 ms | 146.9 ms |
| literature_search | 54.3 ms | 72.0 ms |
| sufficiency_check | 35.9 ms | 80.2 ms |
| rank_evidence | 22.8 ms | 36.4 ms |
| generate | 11181.2 ms | 21888.7 ms |
| verify_claims | 3.0 ms | 24.2 ms |
| resistance_check | 9.2 ms | 17.1 ms |
| rule_gate | 2.5 ms | 4.6 ms |

Network and model times vary from run to run, so compare large differences only.
