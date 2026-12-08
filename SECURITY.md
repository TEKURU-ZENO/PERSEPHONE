# Security Policy & Research Prototype Posture

## 1. Local Research Security Prototype (Not Clinical/HIPAA Certified)
PERSEPHONE is an **exploratory computational oncology research platform**. Its security controls (`auth_rbac.py` and `case_store.py`) represent a **local/containerized research security prototype**, not an enterprise identity, EHR integration, or certified HIPAA-compliant production environment:
- **No Protected Health Information (PHI) Ingestion:** PERSEPHONE must ONLY be used with de-identified research cohorts or de-identified local cases. HL7 FHIR R4 / mCODE ingestion strips direct identifiers (`name`, `birthDate`) by default and caps ages `>90`. Nested case payloads containing Safe Harbor identifier fields (`name` in patient context, `birthDate`, `ssn`, `email`, `phone`, `address`, `mrn`) or synthetic markers are rejected by `validate_deidentified_case`.
- **Encrypted De-Identified Case Storage & Audit Chain:** De-identified cases stored via `/cases/save` are encrypted in SQLite with AES-256-GCM (PBKDF2-HMAC-SHA256 derived key + per-write nonce + AAD) and logged in a SHA-256 hash-chained `case_audit_log`. Browser `localStorage` is NOT used for patient persistence. For any authenticated deployment (`PERSEPHONE_REQUIRE_AUTH=1`), an external key (`PERSEPHONE_CASE_STORE_KEY` or `PERSEPHONE_MASTER_KEY_FILE`) and `PERSEPHONE_AUTH_SECRET` must be provided; co-located `.master_key` generation is restricted to loopback dev mode only.
- **No Federated Clinical Auth / Production Controls:** Local HMAC-SHA256 bearer session tokens (`persephone_tok.*`) and RBAC scopes are self-contained research controls—not OIDC/SAML/SMART-on-FHIR federation, enterprise KMS/HSM key rotation, mTLS, or SOC2/HIPAA/FDA compliance.

---

## 2. Research Prototype Disclaimer
> [!WARNING]
> PERSEPHONE is designed exclusively for computational oncology research, benchmarking, and decision-support prototyping. It is **not HIPAA-certified and not approved by the FDA or any global regulatory body for clinical practice, medical diagnosis, or active patient care**. Never enter real identifiable PHI into local research instances. All clinical projections and trial shortlists require verification by board-certified oncologists using validated clinical workflows.

---

## 3. Reporting Vulnerabilities
If you discover a security vulnerability or algorithmic integrity gap in the platform:
1. Do not open a public issue on GitHub.
2. Report the vulnerability privately to the project maintainers at `dev.mehta@persephone-oncology.org`.
3. Please include reproduction steps, environment details, and affected components.
