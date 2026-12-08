# PERSEPHONE Clinical-Review Freeze & Blinded Evaluation Contract (`Workstream O`)

> [!WARNING]
> **External Human Clinician Gate (`Item 15 / Workstream O`):** Technical engineering, multimodal validation, adversarial safety hardening, and scientific evidence reconciliation are **FROZEN** (`14/14` technical items complete). **Independent human clinician review (`>= 200` de-identified cases, `>= 2` board-certified medical oncologists + molecular pathologist + oncology pharmacist) has NOT YET BEEN EXECUTED and must NEVER be simulated or fabricated by AI.**

## 1. Frozen Technical & Safety Configuration

1. **Baseline Protected Commit:** `d4630eef42a0e4020cb467bdee094309457156c5` (`main`, `28/28` artifacts SHA-256 verified intact).
2. **Evidence Branch:** `evidence/final-scientific-proof` (PERSEPHONE scientific-proof package).
3. **Adversarial Safety & OS Boundaries Verified:**
   - `PersephoneKernel.evaluate_authoritative_governance` enforces `DeterministicSafetyGate` on **both** explicit drug requests and blackboard-derived top candidate drugs (`resolved_drug`), with automatic HGVS/dict somatic & germline variant normalization.
   - Uncalibrated ODE parameters (`model_params.json`), RL policies, and `CellGemma` (`BM-09`) are quarantined in `SANDBOX_SIMULATION_HYPOTHESIS` and cannot set or upgrade clinical governance verdicts.
   - Missing labs (`eGFR`, `AST/ALT`, `ANC`, `platelets`, `QTc`), missing diagnosis, or missing trial-protocol measurements deterministically trigger `ABSTAIN` / `INDETERMINATE`.
   - `EncryptedCaseStore` enforces AES-256-GCM encryption at rest (`case_id` AAD), recursive HIPAA Safe-Harbor identifier rejection (`name` in patient context, `birthDate`, `SSN`, email, phone, MRN), synthetic-case blocking, external key support (`PERSEPHONE_CASE_STORE_KEY` / `PERSEPHONE_MASTER_KEY_FILE`), and SHA-256 hash-chained audit logs (local research security prototype; see `SECURITY.md`).
   - `SecurityTokenManager` enforces HMAC-SHA256 RBAC (`researcher`, `clinician_reviewer` case-scoped, `admin`).

## 2. Independent Clinician Review Execution Protocol (`Workstream O`)

- **Case Minimum:** `N >= 200` real, de-identified cases stratified across standard Tier I-A alterations (`50`), acquired/intrinsic resistance traps (`35`), ambiguous fusion-driver/VUS reports (`25`), organ dysfunction & CPIC safety traps (`35`), conflicting longitudinal multimodal trajectories (`30`), and rare-cancer abstentions (`25`).
- **Blinded Specialist Panel:** `>= 2` independent board-certified medical oncologists, `>= 1` molecular genetic pathologist, and `>= 1` board-certified oncology pharmacist external to development, with signed blinding statements.
- **Release Gate:** Scoring via `python scripts/score_clinician_benchmark.py` requires upper 95% Wilson bound on clinician-adjudicated harmful recommendations `< 1.0%` prior to any prospective clinical investigation.

