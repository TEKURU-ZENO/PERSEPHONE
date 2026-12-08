"""
Encrypted Relational Case Store with HIPAA De-identification & Hash-Chained Audit Trail.

Implements Workstream N storage & privacy controls:
- Relational SQLite persistence (`backend/python/security_store/cases.db` or `PERSEPHONE_CASE_DB_PATH`)
- Authenticated Encryption at Rest: AES-256-GCM (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`)
  derived via PBKDF2-HMAC-SHA256 (200,000 iterations) with per-database random salt, per-write 96-bit CSPRNG nonce,
  and `case_id` bound as Additional Authenticated Data (AAD)
- HIPAA Safe-Harbor direct-identifier rejection (`validate_deidentified_case`)
- Synthetic-record blocking (`SYNTHETIC_CASE_MARKERS` from `provenance_contract.py`)
- Append-only SHA-256 hash-chained `case_audit_log` for every `SAVE`, `READ`, `LIST`, and `DELETE`
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.python.compute.common.provenance_contract import PROHIBITED_SYNTHETIC_MARKERS

ROOT_DIR = Path(__file__).resolve().parents[4]
DEFAULT_DB_PATH = ROOT_DIR / "backend" / "python" / "security_store" / "cases.db"

SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
PHI_KEYS = frozenset({
    "ssn", "social_security_number", "email", "phone", "phone_number", "fax",
    "street_address", "home_address", "address", "zip_code", "postal_code",
    "medical_record_number", "medical_record_number_raw", "mrn", "mrn_raw",
    "insurance_member_id", "account_number",
    "patient_name", "full_name", "given_name", "family_name", "first_name", "last_name",
    "birthdate", "birth_date", "dob", "date_of_birth",
    "ip_address", "device_serial", "biometric_id", "photo", "license_number",
})
PHI_SUBJECT_CONTEXT_KEYS = frozenset({
    "patient", "subject", "demographics", "person", "contact", "patient_info",
})
PHI_SUBJECT_NAME_KEYS = frozenset({"name", "telecom"})


def _scan_payload_for_phi(obj: Any, parent_key: Optional[str] = None, depth: int = 0) -> None:
    """Recursively verifies nested dicts/lists contain no Safe-Harbor identifiers or synthetic markers."""
    if isinstance(obj, dict):
        in_subject_ctx = depth == 0 or (parent_key in PHI_SUBJECT_CONTEXT_KEYS)
        for raw_key, val in obj.items():
            key_norm = str(raw_key).strip().lower()
            if val not in (None, "", [], {}):
                if key_norm in PHI_KEYS or (in_subject_ctx and key_norm in PHI_SUBJECT_NAME_KEYS):
                    raise ValueError(
                        f"Direct identifier field '{raw_key}' is prohibited by HIPAA Safe-Harbor de-identification."
                    )
                if key_norm == "age" and isinstance(val, (int, float)) and not isinstance(val, bool) and val > 90:
                    raise ValueError("Age > 90 must be aggregated to <=90 under HIPAA Safe-Harbor de-identification.")
            _scan_payload_for_phi(val, parent_key=key_norm, depth=depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _scan_payload_for_phi(item, parent_key=parent_key, depth=depth + 1)
    elif isinstance(obj, str):
        for rx in PROHIBITED_SYNTHETIC_MARKERS:
            if rx.search(obj):
                raise ValueError(f"Synthetic/demo case marker '{rx.pattern}' rejected by real-data provenance policy.")
        if SSN_RE.search(obj):
            raise ValueError("Potential Social Security Number pattern detected in case payload; de-identify before saving.")
        if EMAIL_RE.search(obj):
            raise ValueError("Direct email identifier detected in case payload; de-identify before saving.")
        if PHONE_RE.search(obj):
            raise ValueError("Direct telephone identifier detected in case payload; de-identify before saving.")


def validate_deidentified_case(case: Dict[str, Any]) -> None:
    """
    Verifies a case dictionary contains no direct HIPAA Safe-Harbor identifiers (recursively across
    nested dicts/lists) and no synthetic demo markers. Raises ValueError on violation.
    """
    if not isinstance(case, dict):
        raise ValueError("Case payload must be a JSON object.")
    cid = str(case.get("id") or "").strip()
    if not cid or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", cid):
        raise ValueError("Case 'id' must be a non-empty alphanumeric/hyphen/underscore identifier (<=128 chars).")

    if case.get("phi_present") is True:
        raise ValueError("Case flagged with phi_present=True cannot be stored prior to de-identification.")

    for rx in PROHIBITED_SYNTHETIC_MARKERS:
        if rx.search(cid):
            raise ValueError(f"Synthetic/demo case marker '{rx.pattern}' rejected by real-data provenance policy.")

    _scan_payload_for_phi(case, parent_key=None, depth=0)


class EncryptedCaseStore:
    """SQLite-backed AES-256-GCM case repository with tamper-evident access & retention logs."""

    def __init__(self, db_path: Optional[Path] = None, master_passphrase: Optional[str] = None) -> None:
        env_db = os.getenv("PERSEPHONE_CASE_DB_PATH", "").strip()
        self.db_path = Path(db_path) if db_path else (Path(env_db) if env_db else DEFAULT_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._passphrase = (
            master_passphrase
            or os.getenv("PERSEPHONE_CASE_STORE_KEY", "").strip()
            or self._load_or_create_local_keyfile()
        )
        self._init_schema()

    def _load_or_create_local_keyfile(self) -> str:
        external_key_path = os.getenv("PERSEPHONE_MASTER_KEY_FILE", "").strip()
        if external_key_path:
            ext_file = Path(external_key_path)
            if not ext_file.is_file():
                raise RuntimeError(f"PERSEPHONE_MASTER_KEY_FILE '{ext_file}' does not exist.")
            return ext_file.read_text(encoding="utf-8").strip()
        strict_auth = os.getenv("PERSEPHONE_REQUIRE_AUTH", "0").strip() in ("1", "true", "TRUE", "yes")
        if strict_auth:
            raise RuntimeError(
                "PERSEPHONE_CASE_STORE_KEY or PERSEPHONE_MASTER_KEY_FILE is required when "
                "PERSEPHONE_REQUIRE_AUTH=1; refusing co-located .master_key beside cases.db."
            )
        key_file = self.db_path.parent / ".master_key"
        if key_file.is_file():
            return key_file.read_text(encoding="utf-8").strip()
        generated = secrets.token_urlsafe(32)
        key_file.write_text(generated + "\n", encoding="utf-8")
        return generated

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS store_meta (
                    meta_key TEXT PRIMARY KEY,
                    meta_value BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS encrypted_cases (
                    case_id TEXT PRIMARY KEY,
                    cancer_type TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    record_origin TEXT NOT NULL,
                    nonce BLOB NOT NULL,
                    ciphertext BLOB NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    created_utc TEXT NOT NULL,
                    updated_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS case_audit_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_utc TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    case_id TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL
                );
                """
            )
            row = conn.execute("SELECT meta_value FROM store_meta WHERE meta_key = 'kdf_salt'").fetchone()
            if row is None:
                salt = secrets.token_bytes(16)
                conn.execute("INSERT INTO store_meta (meta_key, meta_value) VALUES ('kdf_salt', ?)", (salt,))
                conn.commit()
                self._salt = salt
            else:
                self._salt = bytes(row["meta_value"])

        self._aes_key = hashlib.pbkdf2_hmac(
            "sha256",
            self._passphrase.encode("utf-8"),
            self._salt,
            200_000,
            dklen=32,
        )

    def _append_audit(
        self,
        conn: sqlite3.Connection,
        actor_id: str,
        actor_role: str,
        action: str,
        case_id: str,
        detail: str,
    ) -> str:
        last = conn.execute("SELECT entry_hash FROM case_audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        prev_hash = str(last["entry_hash"]) if last else ("0" * 64)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        material = f"{ts}|{actor_id}|{actor_role}|{action}|{case_id}|{detail}|{prev_hash}"
        entry_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()
        conn.execute(
            """
            INSERT INTO case_audit_log (timestamp_utc, actor_id, actor_role, action, case_id, detail, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (ts, actor_id, actor_role, action, case_id, detail, prev_hash, entry_hash),
        )
        return entry_hash

    def save_case(
        self,
        case: Dict[str, Any],
        actor_id: str = "local-loopback-dev",
        actor_role: str = "researcher",
    ) -> Dict[str, Any]:
        validate_deidentified_case(case)
        case_id = str(case["id"]).strip()
        cancer_type = str(case.get("cancer_type") or case.get("diagnosis") or "Unspecified").strip()
        stage = str(case.get("stage") or "Unspecified").strip()
        origin = str(
            (case.get("provenance") or {}).get("record_origin")
            or case.get("record_origin")
            or "CLINICAL_USER_ENTERED_DEIDENTIFIED"
        ).strip()

        plaintext = json.dumps(case, sort_keys=True, ensure_ascii=False).encode("utf-8")
        payload_sha = hashlib.sha256(plaintext).hexdigest()
        nonce = secrets.token_bytes(12)
        aesgcm = AESGCM(self._aes_key)
        ciphertext = aesgcm.encrypt(nonce, plaintext, case_id.encode("utf-8"))
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        with self._connect() as conn:
            existing = conn.execute("SELECT created_utc FROM encrypted_cases WHERE case_id = ?", (case_id,)).fetchone()
            created = str(existing["created_utc"]) if existing else now
            conn.execute(
                """
                INSERT INTO encrypted_cases (case_id, cancer_type, stage, record_origin, nonce, ciphertext, payload_sha256, created_utc, updated_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(case_id) DO UPDATE SET
                    cancer_type = excluded.cancer_type,
                    stage = excluded.stage,
                    record_origin = excluded.record_origin,
                    nonce = excluded.nonce,
                    ciphertext = excluded.ciphertext,
                    payload_sha256 = excluded.payload_sha256,
                    updated_utc = excluded.updated_utc
                """,
                (case_id, cancer_type, stage, origin, nonce, ciphertext, payload_sha, created, now),
            )
            audit_hash = self._append_audit(
                conn,
                actor_id,
                actor_role,
                "UPDATE" if existing else "CREATE",
                case_id,
                f"sha256={payload_sha[:16]} cipher=AES-256-GCM",
            )
            conn.commit()

        return {
            "case_id": case_id,
            "cancer_type": cancer_type,
            "stage": stage,
            "record_origin": origin,
            "payload_sha256": payload_sha,
            "encryption": "AES-256-GCM",
            "updated_utc": now,
            "audit_entry_hash": audit_hash,
        }

    def get_case(
        self,
        case_id: str,
        actor_id: str = "local-loopback-dev",
        actor_role: str = "researcher",
    ) -> Optional[Dict[str, Any]]:
        cid = str(case_id or "").strip()
        if not cid:
            raise ValueError("case_id is required.")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT nonce, ciphertext, payload_sha256 FROM encrypted_cases WHERE case_id = ?",
                (cid,),
            ).fetchone()
            if row is None:
                return None
            aesgcm = AESGCM(self._aes_key)
            try:
                plaintext = aesgcm.decrypt(bytes(row["nonce"]), bytes(row["ciphertext"]), cid.encode("utf-8"))
            except Exception as exc:
                raise ValueError("Case decryption/authentication tag check failed (tampered ciphertext or wrong key).") from exc

            if hashlib.sha256(plaintext).hexdigest() != str(row["payload_sha256"]):
                raise ValueError("Decrypted case SHA-256 mismatch.")
            self._append_audit(conn, actor_id, actor_role, "READ", cid, "AES-256-GCM verified")
            conn.commit()
            return json.loads(plaintext.decode("utf-8"))

    def list_cases(
        self,
        actor_id: str = "local-loopback-dev",
        actor_role: str = "researcher",
        allowed_scopes: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT case_id, cancer_type, stage, record_origin, payload_sha256, created_utc, updated_utc FROM encrypted_cases ORDER BY updated_utc DESC"
            ).fetchall()
            self._append_audit(conn, actor_id, actor_role, "LIST", "*", f"count={len(rows)}")
            conn.commit()

        out = []
        for r in rows:
            cid = str(r["case_id"])
            if allowed_scopes is not None and "*" not in allowed_scopes and cid not in allowed_scopes:
                continue
            out.append({
                "id": cid,
                "cancer_type": str(r["cancer_type"]),
                "stage": str(r["stage"]),
                "record_origin": str(r["record_origin"]),
                "payload_sha256": str(r["payload_sha256"]),
                "created_utc": str(r["created_utc"]),
                "updated_utc": str(r["updated_utc"]),
            })
        return out

    def delete_case(
        self,
        case_id: str,
        actor_id: str = "local-loopback-dev",
        actor_role: str = "admin",
        reason: str = "retention_or_user_request",
    ) -> Dict[str, Any]:
        cid = str(case_id or "").strip()
        if not cid:
            raise ValueError("case_id is required.")
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM encrypted_cases WHERE case_id = ?", (cid,))
            deleted = cur.rowcount > 0
            audit_hash = self._append_audit(
                conn,
                actor_id,
                actor_role,
                "DELETE",
                cid,
                f"deleted={deleted} reason={reason[:80]}",
            )
            conn.commit()
        return {"case_id": cid, "deleted": deleted, "audit_entry_hash": audit_hash}

    def verify_audit_chain(self) -> Tuple[bool, int]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM case_audit_log ORDER BY seq ASC").fetchall()
        expected_prev = "0" * 64
        for r in rows:
            if str(r["prev_hash"]) != expected_prev:
                return False, len(rows)
            material = (
                f"{r['timestamp_utc']}|{r['actor_id']}|{r['actor_role']}|"
                f"{r['action']}|{r['case_id']}|{r['detail']}|{r['prev_hash']}"
            )
            recomputed = hashlib.sha256(material.encode("utf-8")).hexdigest()
            if not hmac.compare_digest(recomputed, str(r["entry_hash"])):
                return False, len(rows)
            expected_prev = str(r["entry_hash"])
        return True, len(rows)
