# Agent Council

The Council runs in Python, under `backend/python/compute/ai_runtime/agents/`. It has 20 agents across five planes.

```
 1. Chief Orchestrator Agent     GOVERNANCE
 2. Patient Twin Agent           PATIENT
 3. Genomics Agent               PATIENT
 4. Pharmacology Agent           PATIENT
 5. Longitudinal Clinical Monitoring Agent PATIENT
 6. Simulation Agent             SCIENTIFIC
 7. Optimization Agent           CLINICAL
 8. Clinical Trials Agent        CLINICAL
 9. Response Intelligence Agent  CLINICAL
10. Counterfactual Reasoning Agent CLINICAL
11. Knowledge Graph Agent        EVIDENCE
12. Graph-RAG Agent              EVIDENCE
13. Evidence Agent               EVIDENCE
14. Clinical Memory Agent        EVIDENCE
15. Research Intelligence Agent  EVIDENCE
16. Safety Agent                 GOVERNANCE
17. Validation Agent             GOVERNANCE
18. Governance & Clinical Abstention Agent GOVERNANCE
19. Explainability Agent         GOVERNANCE
20. Clinical Report Agent        GOVERNANCE
```

## What an agent reports

Each agent reports what it computed from the patient record it was given. An agent without the data it needs reports that it did not run; it does not fill in a value. Agents do not report a confidence unless one was computed. The debate transcript shows what each agent returned, and nothing else.

The OS pipeline (`compute/os/kernel.py`) runs the lab safety check, which sets the decision, then every Council agent in order through `agents/runner.py`. Each agent is reported as ran, no data, needs a model, or failed, and its output is shown beside the decision without changing it. Labs in an implausible unit are refused before any rule reads them. The Council is run through `compute/ai_runtime/agents/runtime.py`.

Language models are optional. Where one is used, it is called through `compute/ai_runtime/` and its output is checked by the rule gates, which it cannot override.
