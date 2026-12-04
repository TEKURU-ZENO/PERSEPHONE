# PERSEPHONE engineering review

Written 2026-11-12 after a full pass over the code, the results and the running app. The review is split by discipline: AI, oncology and drug safety, front end, back end, infrastructure and data, and reinforcement learning and agents. Each section lists what holds up, what does not, what was fixed in this pass, and what is still open. Every number comes from a saved result in `research/results/` or from this pass's own checks.

## Where the project stands

The founding paper's nine layers, eight modules and fourteen agents are mapped against the code, with the status of each, in [`VISION_ALIGNMENT.md`](VISION_ALIGNMENT.md).

**What it is.** PERSEPHONE is a research platform for precision oncology: about 55,000 lines of Python and JavaScript across 20 subsystems.

**Its strongest part is the evidence pipeline.** The pipeline works in a fixed order:

1. It retrieves evidence from five public sources.
2. A language model may answer only from what was retrieved.
3. Every claim is checked against its quoted source.
4. Resistance rules and a rule gate have the last word.

**The pipeline has been tested more carefully than most academic tools.** Five held-out answer keys were each run once, under designs written in advance.

**The headline result** is the head-to-head on 51 cases keyed on the Cancer Genome Interpreter:

| | PERSEPHONE | gpt-oss:20b on its own |
|---|---|---|
| Unsafe answers | 2.0% | 39.2% |
| Appropriate answers | 52.9% | 37.2% |

- **Safety:** the difference in unsafe answers is −37.2 points (95% interval −49.2 to −23.3).
- **Appropriate answers:** the gain is not shown, because the interval includes 0.

**The weaknesses are of three kinds:**

- **Over-abstention.** The pipeline declines too often when the right drug is already in its evidence.
- **Engineering hygiene.** Security, deployment and the dashboard had gaps that a research codebase can live with but a shared one cannot.
- **Clinical validation.** There is no clinician review, no licensed knowledge base and no prospective test.

## AI: evidence pipeline and models

**Holds up**

- **Fixed retrieval-first order.** The pipeline is a fixed graph of steps (`evidence_rag/pipeline.py`). The model cannot skip claim verification, the resistance check or the rule gate.
- **Checked claims.** Each claim needs an exact quote from a retrieved source, and an entailment model checks that the source supports it.
- **Bounded agent steps.** Follow-up searches are capped at two. A second model call happens only to repair a failed answer, or, with phase B on, to reconsider an abstention.
- **Honest evaluation.**
  - Each design is hashed into its test set's manifest before the run.
  - Every test run is written to a ledger.
  - An interval decides each claim, and results are reported even when they go against the project.

**Does not hold up**

- **The pipeline declines too often.** In the head-to-head, llama3:8b missed 44 treatment-case runs, and in 36 of them the right drug was already in the retrieved evidence:

  | How it missed | Runs |
  |---|---|
  | Model abstained | 26 |
  | Evidence judged insufficient | 10 |
  | Recommended something the key does not list | 8 |

- **Weak outside BCR::ABL1.** On the 24 cases without BCR::ABL1, PERSEPHONE was appropriate 27% of the time against 56% for gpt-oss:20b on its own. The interval for that gap excludes 0.
- **No unseen test set is left.** All five held-out sets have been looked at. Phase B, the pipeline's existing fix for over-abstention, gained +3.1 points on its one test (interval −8.2 to +15.3), so it stays off until it can be tested on new cases.
- **The default model is slow.** gpt-oss:20b is now the default under the rule set in advance, but it takes about 32 seconds per run against 6.5 for llama3:8b, and needs 13 GB.

**Fixed in this pass**

- **Token budget for reasoning models.** 8 of gpt-oss:20b's 102 runs on its own failed because it spent its 2,000 output tokens reasoning and never answered.
  - Reasoning models (gpt-oss, deepseek-r1, qwq, qwen3, magistral) now get 6,000 output tokens and a 16,384-token window. Other models keep 2,000 and 8,192.
  - `PERSEPHONE_OLLAMA_MAX_TOKENS` and `PERSEPHONE_OLLAMA_CONTEXT` override both (`evidence_agent.py`, `ollama_budget`).

**Open, in priority order**

1. **A new held-out set, before any accuracy change.** Candidates:
   - CIViC evidence accepted after the first CIViC test's snapshot. That snapshot is only 9 days old, so this needs time to accumulate.
   - A licensed knowledge base such as OncoKB.
   - Cases written and keyed by clinicians.
2. **Test the shortlist step.**
   - **What it does:** it is built (`pipeline.py`, `_shortlist`). Before the model answers, it lists the drugs CIViC or MOAlmanac support at tier 1 or 2 for this disease and gene, leaving out any with evidence against them, strongest first. The model must recommend one with a quote, or abstain and say why none fits.
   - **Status:** off unless `PERSEPHONE_SHORTLIST=1`, because it has no test yet.
   - **Test design:** written before any test data, in `research/preregistration/shortlist.md`. It is to be locked into the next held-out set.
3. **Classifier for wrong abstentions.** Train a small model on the roughly 800 saved runs to predict when an abstention is wrong given the retrieved evidence. Fine-tuning the language model itself would not help: it is not missing knowledge, and gpt-oss:20b cannot be fine-tuned on an 8 GB card.

## Oncology and drug safety

**Holds up**

- **Answer keys from outside curators.** CIViC, MOAlmanac, FDA companion diagnostics, current FDA labels and the Cancer Genome Interpreter, each with its source snapshot hashed.
- **Resistance looked up by code.** The resistance check finds curated resistance evidence itself rather than trusting the model to notice it.
- **Unrecorded point mutations.** A drug aimed at a gene is not offered for a point mutation no curated source records, since one amino acid change can stop a kinase inhibitor working.
- **Deterministic patient rules.** The rule gate covers biomarker, dose, allergy, organ function (KDIGO) and pharmacogenomics (CPIC) rules.

**Does not hold up**

- **Interaction coverage was thin.** `safety_rules.json` had 17 interaction rules for 63 drugs, so most interactions were never checked.
- **"Mutation" in a fusion-driver gene.** The one unsafe answer in the head-to-head came from a record of an "ALK mutation" in lung cancer. The pipeline read it as ALK-positive (a fusion) and recommended crizotinib, which the key lists as one to avoid.
- **Dated and incomplete keys.** The keys are partly from 2022 and list what each source records, not every acceptable option.
- **No clinician review.** No clinician has reviewed the cases or the answers.

**Fixed in this pass**

- **Label interaction check** (`pipeline.py`, `_label_interactions`). For each recommended drug, the pipeline reads the Drug Interactions section of its FDA label and looks for the patient's current medications by name.
  - **A match** asks for oncologist sign-off and quotes the label. It never blocks, because a label mention can mean anything from "avoid" to "monitor".
  - **Labels missing from openFDA** are read from DailyMed's copy of the same label. osimertinib, for example, has no openFDA label; its DailyMed interaction section is now found. A section found in neither source is reported in the notes.
  - **The curated interaction rules still run** as before.
- **Unclear variant type** (`resistance.py`, `check_unclear_variant_type`).
  - **Genes covered:** ALK, ROS1, NTRK1–3, NRG1 and RET, whose targeted drugs treat a rearrangement.
  - **What triggers it:** the record says only "mutation" for one of these genes, and the evidence aims the proposed drug at it.
  - **What happens:** the pipeline abstains and asks for the alteration type.
  - **Exception:** RET in thyroid cancer is exempt, because RET point mutations are themselves treated there.
  - **Measured on saved runs (exploratory, since the cause was found on these cases):**
    - In the head-to-head, the rule removes the 3 unsafe crizotinib answers. It also holds back 3 lorlatinib answers the key counted as right, since lorlatinib covers most ALK point mutations too.
    - On the earlier test sets it changes nothing, because the only matching cases there are RET in thyroid cancer.

**Open**

- **Licensed interaction source.** The label check depends on a medication being named in the label text. A licensed interaction database, or a mapping from each medication to its enzyme classes (strong CYP3A inhibitor and so on), would catch interactions the label states by class only.
- **Clinician review** of the five answer keys and of a sample of answers.

## Front end: dashboard

**Holds up**

- **No build step.** A plain-JavaScript dashboard with 22 panels, served by the gateway.
- **Escaping in the evidence panel.** It escaped source and model text and showed each claim's verification state.

**Does not hold up**

- **HTML insertion everywhere.** There are about 207 places where text is placed into the page as HTML.
  - Four panels showed model output or text from outside sources without escaping, so a prompt injected into a source could have run script in the dashboard: Graph-RAG, tumor board, clinical trials, research.
  - The research panel's own escaping did not escape quotes, so a source URL could break out of its link.
- **Misleading confidence.** The tumor board showed "0%" for agent confidence that was never measured, and averaged unmeasured values into an "overall confidence".
- **Unpinned libraries.** Two outside libraries loaded at "latest" (lucide and Chart.js), so a new release could change or break the page.
- **Little accessibility work.** Only one file uses ARIA attributes.
- **No front-end tests,** and no lint beyond a syntax check.

**Fixed in this pass**

- **Shared escaping.** `src/utils/escape.js` provides `escapeHtml`, `safeUrl` and `percentOrDash`. All four panels now escape source and model text, encode trial IDs in links, and accept only http and https URLs.
- **Confidence.** Agent and overall confidence now read "not measured" when nothing was measured.
- **Pinned libraries:** lucide 0.460.0 and Chart.js 4.4.1.
- **Checked in the browser.** The dashboard loads under the new content security policy, with no blocked resources and the escape module served.

- **The rest of the dashboard, in a second pass.**
  - A scanner (`tests/static/html-templates.js`) reads every template literal that builds HTML across the 25 dashboard files and sorts each `${...}` into one of three kinds:
    - already escaped
    - markup built in the same file
    - data
  - All 629 data values found are now passed through `escapeHtml`.
  - Three helper parameters that receive markup from their callers are marked `${/* html */ name}`.
  - A new test (`tests/static/html-escaping.test.js`) runs the scanner on every test run and fails on any unescaped data value, so new code cannot reintroduce the problem. It checks about 940 interpolations.
- **Checked in the browser with a hostile record.**
  - **The record:** a fictional test patient whose name was an HTML image tag with a script handler.
  - **What was clicked:** all 17 tabs and their main actions.
  - **The result:** no tag or entity appeared as visible text, and the injected script never ran.
- **Validation panel crash.** The panel crashed on load because the runtime now reports unidentifiable intervals as text ("not estimable"). It now shows the text.
- **Response module no longer invents inputs or estimates** (`backend/python/compute/response_intelligence`).
  - **What it did:**
    - Filled missing inputs with fixed values: BRCA1, olaparib, an HRD score of 58, an IC50 of 1.8 µM, a TIL density of 0.45.
    - Filled whole modalities when any one value was sent, for example a purity of 72.5 labelled "WSI segmentation".
    - From these, reported response rates, survival, kinetics, resistance risk and "escape pathways" using hand-set rules: any PARP inhibitor with HRD got 75% in any cancer.
    - Gave every one an interval of plus or minus a constant and a confidence that only counted the filled-in fields.
    - "Detected" BRCA reversion or EGFR gatekeeper mutations from the ctDNA level alone.
    - Turned an empty request into a prediction for olaparib in a BRCA1 tumor, and crashed on a blank HRD field.
  - **Now:**
    - **Inputs:** only provided values are used. Missing ones stay empty and are listed. No confidence is attached.
    - **What it reports:** HRD, TMB and MSI status against established cut-offs. HRD is positive at a score of 42 or more, or on a BRCA1/2 variant the record calls pathogenic; a VUS or unclassified BRCA variant does not count. TMB is high at 10 mut/Mb.
    - **Everything else** comes back as not available, with the reason: no outcome-validated model exists for it.
    - **Resistance** is left to the evidence pipeline's curated check.
  - **Where it changed:** the dashboard tab, the agent's blackboard output, and both test suites were rewritten to this contract. 16 new Python tests include an empty-record check against every old default value.

**Open**

- **Accessibility, done.** `src/utils/a11y.js` turns every tab bar into an ARIA tab list with arrow-key navigation and hides decorative icons from screen readers. The patient form is now a labelled dialog that takes focus and closes on Escape, and keyboard focus always shows a visible ring.
- **Patient entry first, done.** Saving a patient opens Research Intelligence on the Evidence Pipeline sub-tab, which is now that panel's first view.

## Back end: gateway and compute runtime

**Holds up**

- **No outside dependencies.** Both servers use only the standard library.
- **Thread-safe shared state.** The Python runtime's shared state (event bus, observability, evidence sources) is already guarded by locks.

**Does not hold up (before this pass)**

- **Path traversal in audit logs.** The gateway wrote audit logs to a file named from the request's own ID. An ID such as `../../x` wrote outside the audit folder.
- **Unbounded request bodies** on both servers.
- **Open to the whole network.** The gateway listened on every network interface, so patient records and audit logs were open to the local network.
- **One request at a time.** The Python runtime served requests one after another, so a minutes-long evidence run blocked every other call, health checks included.
- **Open CORS.** The Python runtime sent `Access-Control-Allow-Origin: *`.
- **Query strings dropped.** The gateway did not pass query strings on to the runtime.

**Fixed in this pass**

- **Gateway** (`backend/node/server.js`):
  - Audit IDs are reduced to plain characters, and an existing entry is never overwritten.
  - Request bodies are capped at 2 MB.
  - Static files are served only from inside the dashboard folder.
  - Security headers are sent, including a content security policy.
  - It listens on 127.0.0.1 unless configured otherwise, has a timeout for long runs, and passes query strings through.
- **Compute runtime** (`backend/python/app.py`, `config/settings.py`):
  - One thread per request, and request bodies capped at 2 MB.
  - CORS limited to the dashboard's origin.
  - Host, port and debug mode set from the environment.
- **Audit logs out of git.** Audit logs hold patient data and are now in `.gitignore`.
- **New test.** `tests/integration/gateway-security.test.js` checks traversal attempts, oversized bodies and headers.

**Open**

- **Login and roles.** There is no login. The servers are safe only on one machine. Anything shared needs authentication, role-based access and an audit trail of who saw what.
- **Routing.** The runtime's routing is a 640-line chain of `if` statements, and errors return the raw exception text. A small router with typed request models (the project already uses Pydantic) would fix both.

## Infrastructure and data

**Holds up**

- **Provenance.** Every benchmark snapshot, result and design is hashed. Evidence responses are cached with a fixed lifetime. Continuous integration runs both test suites and weekly integrity checks of trial IDs and safety rules.

**Does not hold up (before this pass)**

- **`docker-compose.yml` did not run PERSEPHONE.**
  - It had no Python runtime.
  - Its gateway service only printed "standby".
  - The dashboard container ran a redirect to a gateway not inside the image.
  - It started a Neo4j database no code uses, with its password written into the file.
- **Stale configuration file.** `.env.example` listed variables the code never reads and none of those it does.

**Fixed in this pass**

- **New `docker-compose.yml`:**
  - Runs the compute runtime and the gateway, with the gateway waiting on the runtime's health check.
  - Ports are published on 127.0.0.1 only.
  - Named volumes hold the evidence cache and the audit logs.
  - An optional `llm` profile adds Ollama.
- **Dockerfiles** for both services run as a non-root user, and `.dockerignore` keeps out patient data, caches and benchmark answers.
- **`.env.example`** now lists only the variables the code reads.
- **CI job.** A new job builds the images, starts the stack and checks the gateway reaches the runtime.
- **Not verified locally:** Docker is installed here but its engine was not running, so the images have not been built yet; the CI job will be the first build.

- **Test runs no longer change tracked files.**
  - **The problem:** the Node suite trained a policy that overwrote `backend/python/checkpoints/patient-a_dqn.pt` and added a folder under `experiments/runs/`.
  - **The fix:** training now writes where `PERSEPHONE_CHECKPOINT_DIR` and `PERSEPHONE_RUNS_DIR` point, defaulting to the repository folders. CI and the README's test instructions point both at a temporary folder.
  - **Checked:** after both suites, git showed no change to the tracked checkpoint or run folders.
  - **Run numbering:** run folders are now numbered from the highest existing one, so a removed folder can no longer make two runs share a name.
- **Pinned dependencies.**
  - `backend/python/requirements.lock` pins the exact versions the results were made with: 30 packages, including torch 2.14.1.
  - CI, the Docker image and the README install from it.
  - Each pinned version was checked to exist for Python 3.12 on Linux, which CI and Docker use.

**Open**


## Reinforcement learning and agents

**Holds up**

- **Validated on real data.** The tumor model was validated on real longitudinal PSA data (Bruchovsky intermittent androgen suppression trial, 90 patients). It reports, honestly, that its parameters are not identifiable from PSA alone, with confidence intervals marked "not estimable" rather than invented.
- **Single source of progression rules.** Progression rules are shared by the simulator, the dashboard service and the reinforcement learning environment.
- **No invented confidence.** The agent council reports no confidence where none was measured.

**Does not hold up**

- **The dosing policy has no clinical basis.** It is trained on a simulator whose parameters cannot be identified from the data. It can show the method, but not that any schedule would help a patient.
- **Agents are wrappers.** Most of the 20-plus council agents wrap rules or a model call. Agreement among agents built on the same evidence is not independent confirmation, and should not be shown as consensus strength.

**Open**

- **Label policy outputs as simulations.** Report each dosing policy against the simulator's own parameter uncertainty, and label it as a simulation everywhere it appears.
- **Keep the evidence pipeline the only agent that recommends.** The other agents should explain or check, not recommend.

## What "global level" would take

These are beyond code changes, and mostly beyond what one developer can do alone.

1. **Clinician-adjudicated evaluation.** Oncologists key new cases and blind-score answers from PERSEPHONE and from other systems, including frontier hosted models. This needs model API keys, which this machine does not have.
2. **A licensed knowledge base.** OncoKB or a commercial interaction database, for current, graded evidence.
3. **Standard data input.** FHIR and mCODE, so records come from hospital systems instead of being typed in.
4. **Security and privacy.** Login, role-based access, encryption, and an access log fit for health data.
5. **A regulatory path.** A software-as-a-medical-device plan if it ever supports real decisions: the FDA's clinical decision support criteria, IEC 62304 for the software lifecycle, ISO 14971 for risk management, and a model card per model.
6. **A silent prospective trial.** Run alongside a tumor board without influencing it, comparing its answers with the board's decisions.

## Tests after this pass

- **Python:** 743 tests pass, including 11 new ones for this pass's pipeline changes and a rewritten response module suite.
- **Node:** 35 of 35 suites pass, with both servers running. This includes the new gateway security and dashboard escaping suites.
- **Dashboard:** checked in the browser.
- **Nothing committed.**

---

## Addendum (2026-12-04): Master Implementation & Completion Pass (v2.0)

In the v2.0 completion pass (`docs/PROJECT_ROADMAP.md`, `research/results/master_benchmark_portfolio.md`), the remaining engineering and scientific gaps identified above were addressed:

1. **Real-Data Provenance & Purge (`provenance_contract.py`):** Replaced all synthetic/toy CSVs and JSONs in `datasets/` with SHA-256-verified TCGA-OV (`N=584`) and GDSC2+DepMap (`12` cell lines, `228` IC50s) extracts; removed fake ClinVar/DrugBank entries; purged the SHA-256 hash-fabricated IC50 generator in `sensitivity_predictor.py`; separated sandbox simulation parameters from serial patient calibration.
2. **OS Kernel & Tamper-Sensitive Replay (`compute/os/`):** Replaced singleton global `BlackboardMemory`/`OSEventBus`/`ProvenanceLedger` state with per-run isolation (`run_state.py`), topological wave parallelism (`DAGScheduler`), post-pipeline `evaluate_authoritative_governance` (including `DeterministicSafetyGate`), and a real `CaseReplayEngine` achieving `100%` tamper recall (`40/40`) and `0%` clean false divergence (`BM-14`).
3. **Multimodal Ingestion, Imaging & Pathology:** Added HL7 FHIR R4 + mCODE ingestion/export (`fhir_mcode.py`), GRCh37/38 build-locked VCF parsing + somatic/germline separation (`BM-06`), calibrated Explicit/Implicit-VR DICOM Part 10 + RECIST 1.1 (`BM-10`), and Ruifrok–Johnston H&E stain deconvolution + OOD glass refusal (`BM-11`).
4. **Validated Outcome Models & Calibrated Twin:** Added `< 3` visit refusal (`calibrated_twin.py`), Visit-2 RECIST 1.1 Early ORR validated externally on held-out `Study_4` (`AUROC 0.8468` vs `0.5205`, `BM-03`), and Pan-Cancer Age+Stage Penalised Cox OS across `7/11` promoted TCGA cohorts (`BM-04`).
5. **Fresh Held-Out Safety Benchmark (`independent_benchmark_v6`):** Created a 40-case non-overlapping CGI/CPIC/organ-trap benchmark (`0%` overlap with `v1..v5`), achieving `0.0%` unsafe rate vs `20.0%` ungated baseline (`BM-12`).
6. **Security & Workstation UI (`compute/security/`):** Added HMAC-SHA256 RBAC bearer tokens (`researcher`, `clinician_reviewer`, `admin`), AES-256-GCM SQLite case encryption at rest with HIPAA Safe-Harbor identifier checks and hash-chained audit logs, unified CAIR/Evidence-RAG provider routing, mounted Panel `2.0`, and removed all remaining UI mock fallbacks (`957/957` HTML template interpolations verified escaped).
7. **Remaining External Gate (`docs/CLINICIAN_REVIEW_FREEZE.md`):** Independent multi-specialist human clinician review (`N >= 200` cases) is frozen and packaged for external board-certified oncology reviewers.
