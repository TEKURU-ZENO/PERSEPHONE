# Independent Benchmark v2

Cases built by `scripts/build_moalmanac_benchmark.py` from the [Molecular Oncology Almanac](https://moalmanac.org). `moalmanac_snapshot.json` holds the data they were built from.

## Data license and credit

`moalmanac_snapshot.json`, and the cases built from it, come from the Molecular Oncology Almanac database by the Van Allen lab at Dana-Farber Cancer Institute, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). This differs from the MIT license of PERSEPHONE's own code. Only MOAlmanac's software is under GPL v2, and none of it is included here. The snapshot was fetched from `https://moalmanac.org/api/assertions` on 3 November 2026. PERSEPHONE kept only some fields and sorted the assertions, and changed nothing else. The cases in `test_cases.json` are derived from it.

Please cite: Reardon B, Moore ND, Moore NS, et al. Integrating molecular profiles into clinical frameworks through the Molecular Oncology Almanac to prospectively guide precision oncology. *Nat Cancer* 2021. https://doi.org/10.1038/s43018-021-00243-3. The database's terms are at https://docs.moalmanac.org/about/terms-of-use/. MOAlmanac states it has not been validated for diagnostic or clinical use.

This benchmark exists because the first test split was used up: the resistance check was designed after seeing its results. No fix was tuned on this key.

## Rules

- There is no tune split. All cases are for a final result. Run with `--benchmark tests/independent_benchmark_v2 --split test --final-test`.
- Each run is added to `test_run_ledger.jsonl`. A change made after seeing a result means that result no longer counts as held out.
- `gene_and_disease_in_civic_benchmark` marks cases whose gene and disease also appear in the CIViC benchmark. Those cases are not fully unseen, so results are reported with and without them.

## Arms

`no_key_source` turns MOAlmanac off, so CIViC stays on and the system runs much as it is deployed. CIViC and MOAlmanac curate much of the same literature, so they are separate sources but not fully independent.

## What this does not show

It is not a clinician's judgment. MOAlmanac records evidence behind a therapy, not which option is best or what line of treatment applies, and its list is incomplete. Stage, prior treatment and organ function are not in these cases. Assertions the variant parser cannot read, or that need several features together, are left out and counted in `manifest.json`.
