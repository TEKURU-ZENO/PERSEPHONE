# PERSEPHONE: research vision against the code

Written 2026-11-12. It sets the founding paper, *PERSEPHONE: Predictive Evolutionary Reasoning System for Explainable Precision Healthcare & Oncology Network Engine*, against what this repository does today.

## How to read this

Each part of the paper gets one of five statuses:

| Status | Meaning |
|---|---|
| **Built and tested** | Works, and has been measured on data it was not built from |
| **Built, untested** | Works and has unit tests, but has no measured accuracy |
| **Simulation only** | Runs on a model, but nothing shows it would help a patient |
| **Partial** | Some of what the paper describes exists |
| **Not built** | Nothing yet; the "Needs" column says what it would take |

The rule throughout the project holds here too: nothing on screen may look like a measurement when it is not one.

## Seven objectives

| # | Objective | Status | Where it stands |
|---|---|---|---|
| 1 | Precision oncology intelligence | **Built and tested** (targeted therapy) | The evidence pipeline was tested on five held-out answer keys. On 51 Cancer Genome Interpreter cases it gave unsafe answers 2.0% of the time, against 39.2% for gpt-oss:20b on its own (`research/results/head_to_head_cgi.md`). It is not yet better at naming the right drug outside BCR::ABL1. |
| 2 | Temporal cancer evolution modeling | **Built and tested** (PSA only) | Lotka–Volterra plus a learned neural correction (a hybrid neural ODE) forecasts cycle-2 PSA better than Lotka–Volterra alone on 41 held-out IAS patients: −0.13 log-PSA RMSE (95% interval −0.20 to −0.06). It did not beat a single-exponential baseline there (`research/results/hybrid_ode.md`). In a second test, on cycle 3, the hybrid stacked with the single exponential had lower mean error than the single exponential on 31 held-out patients: −0.45 (−0.84 to −0.09), better for 18 of the 31 (`research/results/next_cycle.md`). On a second cohort (lung and bladder lesion diameters, 292 held-out patients) the same recipe did not beat the last value (`research/results/tumor_size.md`). Across six cancer types in xenografts it did: −0.122 (−0.145 to −0.099) on 99 held-out tumour models, better for 84 (`research/results/pdx.md`). There is no temporal GNN. |
| 3 | Explainable medical AI | **Partial** | Every recommendation shows its claims, their quoted sources, the checks they passed and the pipeline's steps. There is no structural causal model; the counterfactual lab is a simulation. |
| 4 | Multi-agent collaboration | **Partial** | Twenty-plus council agents share a blackboard. The evidence pipeline is a fixed DAG with bounded follow-up searches. Agents mostly wrap rules or a model call, so their agreement is not independent confirmation. |
| 5 | Digital twin simulation | **Simulation only** | The tumor simulator (RK4, pharmacokinetics, toxicity) is calibrated only on PSA kinetics. |
| 6 | Hallucination-resistant reasoning | **Built and tested** | Retrieval comes first, quotes are checked against their sources, an entailment check runs, then the resistance rules and the rule gate. Abstentions say why. |
| 7 | Adaptive treatment optimization | **Simulation only** | DQN and actor-critic policies are trained on the Lotka–Volterra environment. Results now carry a simulation notice, and a policy says when its weights are untrained. |

## Nine layers

| Layer | Status | What exists | Needs |
|---|---|---|---|
| 1. Data ingestion | **Partial** | Typed patient entry; annotated VCF upload, new in this pass (VEP or SnpEff, every unused line reported); TCGA, CCLE and GDSC feature stores | FHIR or mCODE input from hospital systems; DICOM; clinical notes |
| 2. Knowledge graph | **Partial** | A curated in-memory graph of mutations, drugs, trials and pathways, with path tracing and Graph-RAG; trial IDs checked against ClinicalTrials.gov | A graph that updates itself from sources, with provenance on every edge. Neo4j is not used. |
| 3. Multi-agent ecosystem | **Partial** | See the agent table below | Agents that add independent evidence, not restatements |
| 4. DAG orchestration | **Built and tested** | The evidence pipeline's fixed DAG: intake, normalisation, lookups, sufficiency with follow-ups, ranking, generation, claim verification, resistance check, rule gate. Steps run in parallel where they can. | Conditional routing like the paper's BRCA1 example, kept fixed and testable rather than model-chosen |
| 5. Temporal evolution engine | **Built and tested** (PSA only) | Lotka–Volterra with progression rules shared across simulator, dashboard and RL. A hybrid neural ODE (`calibration/hybrid_ode.py`) beat Lotka–Volterra on held-out cycle-2 forecasts, and stacked with the single exponential (`calibration/next_cycle.py`) beat that baseline on held-out cycle-3 forecasts, each under a design written in advance. | Beating the last value on the second cohort (lung and bladder: not shown); being better for most patients, not only on average; measurements beyond PSA; any link to treatment benefit |
| 6. Digital twin | **Simulation only** | Patient twin, RK4 simulator, regimen scenarios, synthetic cohorts | Calibration on each patient's own longitudinal data, with an uncertainty that has been checked |
| 7. Causal XAI | **Partial** | Claim-by-claim reasoning traces and a counterfactual simulator | A structural causal model with stated assumptions. Counterfactuals from an uncalibrated simulator are not causal estimates. |
| 8. Hallucination resistance | **Built and tested** | Agentic RAG with verified quotes, entailment, conflict detection with follow-up searches, abstentions with reasons, and a resistance check that does not rely on the model | A critic step that has been measured; a test of the shortlist step on unseen cases |
| 9. Reinforcement learning | **Simulation only** | DQN and actor-critic on the Lotka–Volterra environment, in the style of the paper's I²ADT example, with explicit dose holidays | Policies evaluated across the model's parameter uncertainty. Any claim about patients needs prospective data. |

## Eight modules

| Module | Status | Notes |
|---|---|---|
| 1. Genomic intelligence | **Partial** | Variant parsing, COSMIC v3.4 signature fitting, annotated VCF import, and HRD, TMB and MSI status against established cut-offs. FASTA and raw (unannotated) VCF are not read. |
| 2. Oncology simulation | **Simulation only** | Growth, kinetics and resistance under the Lotka–Volterra model. There is no metastasis model. |
| 3. Biomedical RAG | **Built and tested** | CIViC, MOAlmanac, FDA labels (with a DailyMed fallback), PubMed and ClinicalTrials.gov. NCCN cannot be used without a licence. |
| 4. Explainability | **Partial** | Reasoning traces and claim verification are shown. There is no causal graph. |
| 5. Digital twin | **Simulation only** | As layer 6. |
| 6. Clinical trial matching | **Partial** | Registry-verified trials, biomarker and organ matching, negative screening. It is not tested against real eligibility decisions. |
| 7. Drug interaction | **Partial** | 17 curated label rules, plus, new in this pass, the recommended drug's own label checked for the patient's medications by name and by class: strong and moderate CYP3A inhibitors, strong CYP3A inducers, strong CYP2C8 inhibitors, P-gp inhibitors, PPIs and H2 blockers. The classes come from the FDA's index-drug tables. A licensed interaction database would cover more. |
| 8. Imaging intelligence | **Not built** | Removed earlier because it returned made-up output. Needs real images and validated models. |

## Fourteen agents

| Agent in the paper | In the code | Status |
|---|---|---|
| Genome | `genomics_agent`, variant parser, VCF import | Partial |
| Pathway | Knowledge graph path tracing | Partial |
| Literature | Evidence pipeline (PubMed, ClinicalTrials.gov) | Built and tested |
| Drug | Drug normaliser, target rules, rule gate | Built and tested within the pipeline |
| Toxicity | `pharmacology_agent`, organ-function and CTCAE rules, label interactions | Partial |
| Evolution | `simulation`, Lotka–Volterra model | Simulation only |
| Prognosis | Response module, now honest | Not available: no outcome-validated model |
| XAI | `explainability`, pipeline trace | Partial |
| Critic | Claim verification and entailment check | Built and tested, as a check rather than an agent |
| Ethics | None | Not built: needs outcome data broken down by demographic group to audit |
| Trial | `clinical_trials_agent` | Partial |
| Imaging | None | Not built |
| Memory | `memory`, clinical memory workspace | Partial |
| RL Strategy | `optimization` | Simulation only |

## Where the paper and the project's rules differ

- **Accuracy claims.** The paper speaks of forecasting resistance "long before it clinically manifests" and of "risk-free" in silico testing. Neither is shown. The project states only what a held-out test supports, and labels the rest as simulation.
- **Debate.** The paper uses multi-agent debate to resolve contradictions. Here, contradictions trigger more retrieval, and the final word is a fixed rule gate, not a vote between models. That is a deliberate choice for safety.
- **Neural methods.** T-GNNs and neural ODEs are worth testing, but only on data where they can be compared with the current model on cases they have not seen.

## Next steps that would move a status

1. **Done: the hybrid neural ODE** (layer 5) beat Lotka–Volterra on held-out patients. **Done:** stacked with the single exponential, it beat that baseline on mean error for cycle 3 (`research/results/next_cycle.md`). Next would be a second cohort, since it was better for only 18 of 31 patients. **Done:** the second cohort (`research/results/tumor_size.md`): no gain over the last value there. **Done:** six cancer types in xenografts (`research/results/pdx.md`): better than the last value for 84 of 99 held-out tumour models; drug labels as inputs made it worse. See `docs/DATA_SOURCES_AND_PLAN.md`. **CellGemma** (Google DeepMind's cell-response model) was set up offline and cached, with a preregistered test. Its input check rejected bulk cell-line profiles, so the drug-sensitivity test was not run, and its predictions are shown only as labelled hypotheses (`research/results/cellgemma.md`). A four-clone EGFR model (`simulation/egfr_clones.py`) is built but has no kill rates until a source passes.
2. **A fresh held-out evidence set,** to test the shortlist step (objective 1, layer 8).
3. **FHIR or mCODE input** (layer 1), so records come from hospital systems.
4. **A licensed interaction database,** or the full FDA substrate tables (module 7).
