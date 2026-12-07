# PERSEPHONE Cellular Response Intelligence Programme — Preregistration

- **Date:** 2026-12-07
- **Programme:** PERSEPHONE Multimodal Cellular-Response Benchmarking & Adaptive Routing (Workstreams A–D)
- **Epistemic Class:** `EXPERIMENTAL_CANCER_MODEL` (`clinical_translation_allowed: False`). Preclinical perturbation transcriptomics MUST NEVER be presented as patient-level clinical prognosis or equated directly with human IC50/RECIST outcomes.
- **Independent Benchmark Dataset:** `tahoebio/Tahoe-100M` (`metadata/pseudobulk_differential_expression/train-{00000..00005,00025,00050,00075}-of-01026.parquet`) paired with `data/tahoe/drug_metadata.parquet` (`379` drugs with SMILES, `moa-broad`, `moa-fine`, `targets`).

## 1. Benchmark Architecture & Models Compared

Every model is evaluated on **identical Tahoe-100M gene indices, identical held-out condition splits, and identical measured `log2FoldChange` ground truth** (excluding unmeasured `NaN` entries per condition rather than imputing zeros into ground truth):

1. **`Mean-Shift Baseline`:** Training-fold average perturbation response $\bar{\Delta}_{\text{train}}$ (plus `CellGemma` bundled `mean_delta_global` reference check).
2. **`Ridge Chemical+MoA Linear`:** L2-regularised multi-output ridge regressor over chemical SMILES k-mers (3–6-mers + pharmacophoric token counts), $\log_{10}(\text{concentration})$, one-hot `moa-broad`/`moa-fine`, and target-gene indicators (mechanism tags strictly masked under the `Unseen MoA` split so zero mechanism leakage occurs).
3. **`Zo1SingleCellOperator` (`arXiv:2612.04139` Section 4):** Closed-form perturbation operator with diagonal shift shrinkage (`mu_diag = 0.1`), reduced-rank (`rank_r = 128`) closed-form operator ridge solve (`lam = 10.0`), softmax kernel similarity retrieval, and `log1p(kernel_mass)` reliability abstention.
   - *Official Checkpoint Provenance Disclosure:* `huggingface.co/dbrilli/zo1` (referenced by `arXiv:2612.04139`) returns HTTP `401 Restricted/Gated` (`GatedRepoError`). In strict compliance with environment integrity, no gated access bypass is attempted; the published closed-form Section 4 operator is evaluated directly.
4. **`Official google/cellgemma-e4b` (`revision=6212145e0131d3744171739ea5232afc6aaa7c76`):** NF4 GPU + bf16 token embeddings + CPU per-layer embeddings (`PRECISION_NF4_PLE_CPU`), single-prompt unpadded inference (`temperature=0.7`, `max_new_tokens=2048`), official `tahoe` `ExpressionDecoder` over the `1,543`-normalized 100-cell `A549` bundled pseudobulk control, converted to base-2 differential log fold change $\log_2((x_{\text{trt}}+1)/(x_{\text{ctrl}}+1))$.
5. **`AdaptiveCellularResponseRouter` (Workstreams C & D):** Strict nested $K$-fold out-of-fold softmax mixture weights over `{CellGemma-E4B, Zo1SingleCellOperator, Ridge}` driven by leakage-free reliability, dose, target-coverage, and cross-model cosine agreement features, with joint risk-coverage abstention (`abstain_rate` at $50\%$ lowest-confidence coverage).

## 2. Four Generalisation Regimes

1. **`Split 1 — Unseen Perturbation (Drug-Grouped 5-Fold CV on A549)`:** All doses of a held-out drug stay together across `N = 383` (`A549` across `0.05`, `0.5`, `5.0 uM`) conditions.
2. **`Split 2 — Unseen MoA / Mechanism (Group-K-Fold by moa-fine on A549)`:** Excludes `moa-fine == "unclear"` and tests zero-shot transfer to entirely unseen pharmacological mechanisms (with `moa-fine`/`moa-broad` columns hidden from features).
3. **`Split 3 — Unseen Dose / Cross-Dose Transport (A549)`:** Forward dose escalation `{0.05, 0.5 uM} -> 5.0 uM` and reverse de-escalation `{0.5, 5.0 uM} -> 0.05 uM`.
4. **`Split 4 — Cross-Cell-Line Transport (Zero-Shot Context Generalisation)`:** Fit on `A549 0.05 uM` (`N = 187`), evaluated strictly out-of-cell-line on `COLO 205` (`N = 64`), `HT-29` (`N = 64`), and `SW480` (`N = 64`).
5. **`Head-to-Head Official CellGemma-E4B vs Zo-1 vs Router Cohort (A549)`:** Deterministic hash-selected stratified cohort (`sha256("persephone-tahoe-cg-v1:" + drug)`): `12` distinct `moa-fine`-stratified `0.50 uM` drugs plus `4` paired `5.0 uM` dose conditions (`N = 16` GPU-evaluated profiles), held out identically across all competing models with paired `1,000`-replicate bootstrap 95% confidence intervals.

## 3. Evaluation Metrics & Guardrails

- `Pearson Delta` ($\text{corr}(\hat{\Delta y}, \Delta y)$) across all finite measured genes per perturbation.
- `Systema Control-Referenced Pearson Delta` ($\text{corr}(\hat{\Delta y} - \bar{\Delta}_{\text{train}}, \Delta y - \bar{\Delta}_{\text{train}})$) removing global non-specific perturbation stress signatures.
- `DE-Gene Recall@50` (overlap between top-50 predicted $|\hat{\Delta y}|$ genes and top-50 true DESeq2 differentially expressed genes per condition).
- `Sign Direction Accuracy` over significantly perturbed genes (`top-200` true $|\Delta y|$).
- `1D Wasserstein Distance` across gene-wise predicted vs true shift distributions.
- `Risk-Coverage Pearson Delta @ 50% Selective Coverage` using model-internal reliability scores.
- **No Metric Fabrication Rule:** If a statistical baseline or `Zo-1` beats `CellGemma-E4B`, or if `AdaptiveCellularResponseRouter` shows no meaningful gain over the best single model (`CI95` includes `0`), the honest winner is retained and documented verbatim.
