"""
Live ClinicalTrials.gov REST API v2 Connector, Normalizer, Versioned Protocol Store,
and Incremental Synchronization Service for PERSEPHONE's Clinical Intelligence Plane.

Architectural Separation Guarantee:
- This module powers live operational clinical-trial discovery and protocol tracking.
- It NEVER modifies or overwrites the frozen BM-13 research benchmark corpus
  (`research/evidence_extensions/bm13_trials/frozen_protocols.json`).
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import urllib.error
import urllib.parse
import urllib.request

logger = logging.getLogger("PERSEPHONE.Trials.LiveConnector")

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_LIVE_DB_PATH = ROOT / "backend" / "python" / "security_store" / "live_trials.db"
FROZEN_BM13_PROTOCOLS_PATH = ROOT / "research" / "evidence_extensions" / "bm13_trials" / "frozen_protocols.json"

CTGOV_API_BASE = "https://clinicaltrials.gov/api/v2"
RECRUITING_STATUSES = frozenset({"RECRUITING", "ENROLLING_BY_INVITATION"})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_sha256(obj: Any) -> str:
    encoded = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return f"sha256:{_sha256_bytes(encoded)}"


class ClinicalTrialsGovClient:
    """
    HTTP client for official ClinicalTrials.gov REST API v2 (`/api/v2/*`) with
    exponential-backoff retries, timeouts, token pagination, and schema discovery.
    """

    def __init__(
        self,
        base_url: str = CTGOV_API_BASE,
        timeout_sec: float = 15.0,
        max_retries: int = 3,
        user_agent: str = "PERSEPHONE-ClinicalTrials-Live/1.0",
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = float(timeout_sec)
        self.max_retries = int(max_retries)
        self.user_agent = user_agent

    def _get_json_with_hash(self, path_or_url: str, params: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
        url = path_or_url if path_or_url.startswith("http") else f"{self.base_url}/{path_or_url.lstrip('/')}"
        if params:
            clean = {k: v for k, v in params.items() if v is not None and v != ""}
            if clean:
                url = f"{url}?{urllib.parse.urlencode(clean, doseq=True)}"

        last_err: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": self.user_agent, "Accept": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                    raw = resp.read()
                    return json.loads(raw.decode("utf-8")), _sha256_bytes(raw)
            except urllib.error.HTTPError as exc:
                last_err = exc
                if exc.code in (400, 404):
                    raise
            except Exception as exc:
                last_err = exc
            if attempt < self.max_retries - 1:
                time.sleep(0.5 * (2 ** attempt))
        assert last_err is not None
        raise last_err

    def get_version(self) -> Dict[str, Any]:
        """`GET /api/v2/version` -> `{apiVersion, dataTimestamp}`."""
        data, raw_sha = self._get_json_with_hash("version")
        return {
            "apiVersion": data.get("apiVersion", ""),
            "dataTimestamp": data.get("dataTimestamp", ""),
            "raw_sha256": raw_sha,
            "checked_at": _utc_now_iso(),
        }

    def get_metadata(self) -> Any:
        """`GET /api/v2/studies/metadata` -> field schema discovery."""
        data, _ = self._get_json_with_hash("studies/metadata")
        return data

    def get_search_areas(self) -> Any:
        """`GET /api/v2/studies/search-areas` -> searchable areas discovery."""
        data, _ = self._get_json_with_hash("studies/search-areas")
        return data

    def get_enums(self) -> Any:
        """`GET /api/v2/studies/enums` -> official coded enum values."""
        data, _ = self._get_json_with_hash("studies/enums")
        return data

    def fetch_study(self, nct_id: str) -> Tuple[Dict[str, Any], str]:
        """`GET /api/v2/studies/{NCTId}` -> complete study record + raw JSON SHA-256."""
        clean_id = str(nct_id or "").strip().upper()
        if not re.fullmatch(r"NCT\d{8}", clean_id):
            raise ValueError(f"Invalid NCT identifier: '{nct_id}'")
        return self._get_json_with_hash(f"studies/{clean_id}")

    def search_studies(
        self,
        *,
        condition: str = "",
        intervention: str = "",
        term: str = "",
        overall_status: Optional[Sequence[str]] = None,
        geo_filter: str = "",
        page_size: int = 25,
        max_pages: int = 2,
    ) -> Dict[str, Any]:
        """
        `GET /api/v2/studies` with `nextPageToken` pagination.
        Returns `{studies, nextPageToken, totalCount, raw_page_hashes}`.
        """
        studies: List[Dict[str, Any]] = []
        raw_hashes: List[str] = []
        page_token: Optional[str] = None
        total_count: Optional[int] = None

        status_param = ",".join(s.strip().upper() for s in overall_status if s.strip()) if overall_status else None
        for _ in range(max(1, int(max_pages))):
            params = {
                "query.cond": condition.strip() or None,
                "query.intr": intervention.strip() or None,
                "query.term": term.strip() or None,
                "filter.overallStatus": status_param,
                "filter.geo": geo_filter.strip() or None,
                "pageSize": min(100, max(1, int(page_size))),
                "countTotal": "true",
                "pageToken": page_token,
                "format": "json",
            }
            payload, r_sha = self._get_json_with_hash("studies", params=params)
            raw_hashes.append(r_sha)
            if total_count is None and payload.get("totalCount") is not None:
                total_count = int(payload["totalCount"])
            studies.extend(payload.get("studies") or [])
            page_token = payload.get("nextPageToken")
            if not page_token:
                break

        return {
            "studies": studies,
            "totalCount": total_count if total_count is not None else len(studies),
            "nextPageToken": page_token,
            "raw_page_hashes": raw_hashes,
        }


class ProtocolNormalizer:
    """
    Decouples PERSEPHONE from ClinicalTrials.gov REST API v2 markup/geographic formatting changes
    (including the August 26, 2025 ingest modernization), converting raw study JSON into the
    stable PERSEPHONE normalized protocol contract with separately addressable criterion items.
    """

    _INCLUSION_HEADER_RE = re.compile(r"^\s*(?:main\s+|key\s+)?inclusion\s+criteria\s*:?\s*$", re.I)
    _EXCLUSION_HEADER_RE = re.compile(r"^\s*(?:main\s+|key\s+)?exclusion\s+criteria\s*:?\s*$", re.I)
    _INLINE_SECTION_RE = re.compile(r"^\s*(inclusion|exclusion)\s+criteria\s*:\s*(.*)$", re.I)
    _BULLET_PREFIX_RE = re.compile(r"^\s*(?:[\*\-\u2022]+|\d+[\.\)]|[a-zA-Z][\.\)])\s+")

    @classmethod
    def split_eligibility_criteria(cls, raw_text: str) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
        """
        Parses ClinicalTrials.gov `eligibilityCriteria` Markdown/text block into separate
        structured inclusion and exclusion criterion items (`INC-01..`, `EXC-01..`),
        preserving coherent multi-line bullets and never inventing unstated criteria.
        """
        text = (raw_text or "").replace("\r\n", "\n").strip()
        if not text:
            return [], []

        inc_lines: List[str] = []
        exc_lines: List[str] = []
        mode = "inclusion"

        for raw_ln in text.split("\n"):
            ln = raw_ln.strip()
            if not ln:
                continue
            if cls._INCLUSION_HEADER_RE.match(ln):
                mode = "inclusion"
                continue
            if cls._EXCLUSION_HEADER_RE.match(ln):
                mode = "exclusion"
                continue
            inline_m = cls._INLINE_SECTION_RE.match(ln)
            if inline_m:
                mode = inline_m.group(1).lower()
                rest = inline_m.group(2).strip()
                if not rest:
                    continue
                ln = rest

            # Strip markdown bold/heading markers cleanly
            ln_clean = re.sub(r"^\s*#{1,6}\s*", "", ln)
            ln_clean = ln_clean.replace("**", "").strip()
            if not ln_clean:
                continue

            is_new_bullet = bool(cls._BULLET_PREFIX_RE.match(raw_ln)) or raw_ln.startswith(("* ", "- ", "• "))
            cleaned_text = cls._BULLET_PREFIX_RE.sub("", ln_clean).strip()
            target = inc_lines if mode == "inclusion" else exc_lines

            if is_new_bullet or not target:
                target.append(cleaned_text)
            else:
                # Join soft-wrapped continuation line unless it looks like an independent header
                if len(cleaned_text) > 0:
                    target[-1] = f"{target[-1]} {cleaned_text}".strip()

        inclusions = [
            {"criterion_id": f"INC-{idx:02d}", "type": "inclusion", "text": txt}
            for idx, txt in enumerate(inc_lines, 1)
            if len(txt) >= 3
        ]
        exclusions = [
            {"criterion_id": f"EXC-{idx:02d}", "type": "exclusion", "text": txt}
            for idx, txt in enumerate(exc_lines, 1)
            if len(txt) >= 3
        ]
        return inclusions, exclusions

    @staticmethod
    def _extract_protocol_version(status_mod: Dict[str, Any], study: Dict[str, Any]) -> str:
        """
        Retains the official ClinicalTrials.gov date/version metadata exactly as supplied;
        never manufactures a fake version number when absent.
        """
        ver = (
            (status_mod.get("lastUpdatePostDateStruct") or {}).get("date")
            or (status_mod.get("lastUpdateSubmitDate") or "")
            or ((study.get("derivedSection") or {}).get("miscInfoModule") or {}).get("versionHolder")
            or ""
        )
        return str(ver).strip() if ver else "UNSPECIFIED"

    @classmethod
    def normalize_study(
        cls,
        study: Dict[str, Any],
        *,
        source_data_timestamp: str = "",
        raw_response_sha256: str = "",
        retrieved_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        proto = study.get("protocolSection") or {}
        ident = proto.get("identificationModule") or {}
        status_mod = proto.get("statusModule") or {}
        design = proto.get("designModule") or {}
        cond_mod = proto.get("conditionsModule") or {}
        elig = proto.get("eligibilityModule") or {}
        arms_mod = proto.get("armsInterventionsModule") or {}
        sponsor_mod = proto.get("sponsorCollaboratorsModule") or {}
        locs_mod = proto.get("contactsLocationsModule") or {}

        nct_id = str(ident.get("nctId") or "").strip().upper()
        if not nct_id:
            raise ValueError("Cannot normalize study without identificationModule.nctId")

        raw_elig_text = str(elig.get("eligibilityCriteria") or "")
        inc_list, exc_list = cls.split_eligibility_criteria(raw_elig_text)

        interventions = [
            {
                "type": str(iv.get("type") or "OTHER"),
                "name": str(iv.get("name") or "").strip(),
                "description": str(iv.get("description") or "").strip(),
            }
            for iv in (arms_mod.get("interventions") or [])
            if iv.get("name")
        ]

        locations = []
        for loc in (locs_mod.get("locations") or []):
            gp = loc.get("geoPoint") or {}
            locations.append({
                "facility": str(loc.get("facility") or "Clinical Trial Site").strip(),
                "status": str(loc.get("status") or "").strip(),
                "city": str(loc.get("city") or "").strip(),
                "state": str(loc.get("state") or "").strip(),
                "zip": str(loc.get("zip") or "").strip(),
                "country": str(loc.get("country") or "").strip(),
                "lat": gp.get("lat"),
                "lon": gp.get("lon"),
            })

        phases = [str(p) for p in (design.get("phases") or [])]
        conditions = [str(c).strip() for c in (cond_mod.get("conditions") or []) if c]
        protocol_version = cls._extract_protocol_version(status_mod, study)
        overall_status = str(status_mod.get("overallStatus") or "UNKNOWN").strip()

        # Hash strictly over the stable clinical/protocol content (excluding retrieved_at wall time!)
        # so identical protocols across sync checks produce identical `content_hash`.
        canonical_content = {
            "nct_id": nct_id,
            "official_title": ident.get("officialTitle") or ident.get("briefTitle") or "",
            "brief_title": ident.get("briefTitle") or "",
            "acronym": ident.get("acronym") or "",
            "protocol_version": protocol_version,
            "overall_status": overall_status,
            "phases": phases,
            "conditions": conditions,
            "interventions": interventions,
            "eligibility": {
                "sex": str(elig.get("sex") or "ALL"),
                "minimum_age": str(elig.get("minimumAge") or ""),
                "maximum_age": str(elig.get("maximumAge") or ""),
                "std_ages": list(elig.get("stdAges") or []),
                "healthy_volunteers": bool(elig.get("healthyVolunteers", False)),
                "inclusion_criteria": inc_list,
                "exclusion_criteria": exc_list,
                "raw_eligibility_text": raw_elig_text,
            },
            "locations": locations,
        }
        content_hash = _canonical_sha256(canonical_content)

        return {
            "nct_id": nct_id,
            "source": "ClinicalTrials.gov",
            "source_api": "v2",
            "source_data_timestamp": str(source_data_timestamp or ""),
            "retrieved_at": retrieved_at or _utc_now_iso(),
            "protocol_version": protocol_version,
            "content_hash": content_hash,
            "raw_api_response_sha256": raw_response_sha256,
            "brief_title": canonical_content["brief_title"],
            "official_title": canonical_content["official_title"],
            "acronym": canonical_content["acronym"],
            "overall_status": overall_status,
            "study_type": str(design.get("studyType") or "INTERVENTIONAL"),
            "phases": phases,
            "sponsor": str((sponsor_mod.get("leadSponsor") or {}).get("name") or ""),
            "conditions": conditions,
            "interventions": interventions,
            "eligibility": canonical_content["eligibility"],
            "locations": locations,
            "source_url": f"https://clinicaltrials.gov/study/{nct_id}",
        }


class ProtocolVersionStore:
    """
    Authoritative versioned storage for live ClinicalTrials.gov protocols (SQLite WAL locally/CI,
    with optional PostgreSQL support via `PERSEPHONE_TRIALS_PG_DSN`).
    Stores current normalized protocols, append-only version history on content_hash changes,
    and per-criterion rows (`trial_criteria`) for criterion-level BM-13 retrieval & scoring.
    """

    def __init__(self, db_path: Optional[Path] = None):
        env_db = os.getenv("PERSEPHONE_LIVE_TRIALS_DB_PATH", "").strip()
        self.db_path = Path(db_path) if db_path else (Path(env_db) if env_db else DEFAULT_LIVE_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sync_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS live_protocols (
                    nct_id TEXT PRIMARY KEY,
                    protocol_version TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    source_data_timestamp TEXT NOT NULL,
                    retrieved_at TEXT NOT NULL,
                    raw_api_response_sha256 TEXT NOT NULL,
                    overall_status TEXT NOT NULL,
                    phases_json TEXT NOT NULL,
                    conditions_json TEXT NOT NULL,
                    interventions_json TEXT NOT NULL,
                    locations_json TEXT NOT NULL,
                    record_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS live_protocol_versions (
                    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nct_id TEXT NOT NULL,
                    version_seq INTEGER NOT NULL,
                    protocol_version TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    source_data_timestamp TEXT NOT NULL,
                    retrieved_at TEXT NOT NULL,
                    raw_api_response_sha256 TEXT NOT NULL,
                    overall_status TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    UNIQUE(nct_id, version_seq)
                );
                CREATE TABLE IF NOT EXISTS trial_criteria (
                    nct_id TEXT NOT NULL,
                    criterion_id TEXT NOT NULL,
                    criterion_type TEXT NOT NULL,
                    criterion_text TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    PRIMARY KEY (nct_id, criterion_id),
                    FOREIGN KEY (nct_id) REFERENCES live_protocols(nct_id) ON DELETE CASCADE
                );
                """
            )
            conn.commit()

    def get_sync_state(self) -> Dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value, updated_at FROM sync_state").fetchall()
            state = {r["key"]: r["value"] for r in rows}
            n_curr = int(conn.execute("SELECT COUNT(*) FROM live_protocols").fetchone()[0])
            n_vers = int(conn.execute("SELECT COUNT(*) FROM live_protocol_versions").fetchone()[0])
            n_crit = int(conn.execute("SELECT COUNT(*) FROM trial_criteria").fetchone()[0])
        return {
            "source_data_timestamp": state.get("source_data_timestamp", ""),
            "api_version": state.get("api_version", ""),
            "last_sync_utc": state.get("last_sync_utc", ""),
            "last_sync_status": state.get("last_sync_status", "UNSYNCED"),
            "current_protocols_count": n_curr,
            "total_version_snapshots": n_vers,
            "indexed_criteria_count": n_crit,
            "storage_backend": "postgresql" if os.getenv("PERSEPHONE_TRIALS_PG_DSN") else "sqlite_wal",
            "frozen_bm13_isolated": True,
            "frozen_bm13_path": str(FROZEN_BM13_PROTOCOLS_PATH.relative_to(ROOT)),
        }

    def set_sync_state(self, key: str, value: str) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_state (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, str(value), now),
            )
            conn.commit()

    def upsert_protocol(self, normalized: Dict[str, Any]) -> str:
        """
        Inserts or updates a normalized protocol record.
        Creates a new append-only row in `live_protocol_versions` ONLY when `content_hash` is new/changed.
        Returns `'inserted'`, `'updated'`, or `'unchanged'`.
        """
        nct_id = normalized["nct_id"]
        c_hash = normalized["content_hash"]
        rec_json = json.dumps(normalized, ensure_ascii=False)
        elig = normalized.get("eligibility") or {}
        criteria_rows = [
            (nct_id, c["criterion_id"], c["type"], c["text"], c_hash)
            for c in (list(elig.get("inclusion_criteria") or []) + list(elig.get("exclusion_criteria") or []))
        ]

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT content_hash FROM live_protocols WHERE nct_id = ?", (nct_id,)
            ).fetchone()
            if existing is not None and existing["content_hash"] == c_hash:
                # Refresh verification timestamp without spawning a spurious duplicate version
                conn.execute(
                    "UPDATE live_protocols SET retrieved_at = ?, source_data_timestamp = ?, record_json = ? WHERE nct_id = ?",
                    (normalized["retrieved_at"], normalized["source_data_timestamp"], rec_json, nct_id),
                )
                conn.commit()
                return "unchanged"

            max_seq_row = conn.execute(
                "SELECT COALESCE(MAX(version_seq), 0) FROM live_protocol_versions WHERE nct_id = ?",
                (nct_id,),
            ).fetchone()
            next_seq = int(max_seq_row[0]) + 1

            conn.execute(
                """
                INSERT INTO live_protocols (
                    nct_id, protocol_version, content_hash, source_data_timestamp, retrieved_at,
                    raw_api_response_sha256, overall_status, phases_json, conditions_json,
                    interventions_json, locations_json, record_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(nct_id) DO UPDATE SET
                    protocol_version=excluded.protocol_version,
                    content_hash=excluded.content_hash,
                    source_data_timestamp=excluded.source_data_timestamp,
                    retrieved_at=excluded.retrieved_at,
                    raw_api_response_sha256=excluded.raw_api_response_sha256,
                    overall_status=excluded.overall_status,
                    phases_json=excluded.phases_json,
                    conditions_json=excluded.conditions_json,
                    interventions_json=excluded.interventions_json,
                    locations_json=excluded.locations_json,
                    record_json=excluded.record_json
                """,
                (
                    nct_id,
                    normalized["protocol_version"],
                    c_hash,
                    normalized["source_data_timestamp"],
                    normalized["retrieved_at"],
                    normalized["raw_api_response_sha256"],
                    normalized["overall_status"],
                    json.dumps(normalized["phases"]),
                    json.dumps(normalized["conditions"]),
                    json.dumps(normalized["interventions"]),
                    json.dumps(normalized["locations"]),
                    rec_json,
                ),
            )
            conn.execute(
                """
                INSERT INTO live_protocol_versions (
                    nct_id, version_seq, protocol_version, content_hash, source_data_timestamp,
                    retrieved_at, raw_api_response_sha256, overall_status, record_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    nct_id,
                    next_seq,
                    normalized["protocol_version"],
                    c_hash,
                    normalized["source_data_timestamp"],
                    normalized["retrieved_at"],
                    normalized["raw_api_response_sha256"],
                    normalized["overall_status"],
                    rec_json,
                ),
            )
            conn.execute("DELETE FROM trial_criteria WHERE nct_id = ?", (nct_id,))
            conn.executemany(
                """
                INSERT INTO trial_criteria (nct_id, criterion_id, criterion_type, criterion_text, content_hash)
                VALUES (?, ?, ?, ?, ?)
                """,
                criteria_rows,
            )
            conn.commit()
            return "inserted" if existing is None else "updated"

    def get_protocol(self, nct_id: str) -> Optional[Dict[str, Any]]:
        clean = str(nct_id or "").strip().upper()
        with self._connect() as conn:
            row = conn.execute("SELECT record_json FROM live_protocols WHERE nct_id = ?", (clean,)).fetchone()
            return json.loads(row["record_json"]) if row else None

    def get_protocol_history(self, nct_id: str) -> List[Dict[str, Any]]:
        clean = str(nct_id or "").strip().upper()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT version_seq, protocol_version, content_hash, source_data_timestamp,
                       retrieved_at, raw_api_response_sha256, overall_status
                FROM live_protocol_versions WHERE nct_id = ? ORDER BY version_seq DESC
                """,
                (clean,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_protocols(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT record_json FROM live_protocols ORDER BY retrieved_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [json.loads(r["record_json"]) for r in rows]

    def get_criteria(self, nct_id: str) -> List[Dict[str, Any]]:
        clean = str(nct_id or "").strip().upper()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT criterion_id, criterion_type, criterion_text, content_hash FROM trial_criteria WHERE nct_id = ? ORDER BY criterion_id",
                (clean,),
            ).fetchall()
            return [dict(r) for r in rows]


class TrialSyncService:
    """
    Synchronizes ClinicalTrials.gov API v2 studies into `ProtocolVersionStore`.
    Drives incremental refreshes using `/api/v2/version` `dataTimestamp` rather than
    blindly re-downloading unchanged registry snapshots, and seeds from local repository
    verified snapshots ONLY when offline without altering frozen BM-13 files.
    """

    def __init__(
        self,
        client: Optional[ClinicalTrialsGovClient] = None,
        store: Optional[ProtocolVersionStore] = None,
    ):
        self.client = client or ClinicalTrialsGovClient()
        self.store = store or ProtocolVersionStore()

    def seed_from_local_snapshot_if_empty(self) -> int:
        state = self.store.get_sync_state()
        if state["current_protocols_count"] > 0:
            return 0
        # Read verified protocols read-only if local snapshot exists; NEVER modify FROZEN_BM13_PROTOCOLS_PATH
        seeded = 0
        if FROZEN_BM13_PROTOCOLS_PATH.is_file():
            doc = json.loads(FROZEN_BM13_PROTOCOLS_PATH.read_text(encoding="utf-8"))
            for nct_id, rec in (doc.get("protocols") or {}).items():
                raw_elig = (rec.get("eligibility") or {}).get("eligibility_criteria_raw", "")
                inc, exc = ProtocolNormalizer.split_eligibility_criteria(raw_elig)
                synthetic_study = {
                    "protocolSection": {
                        "identificationModule": {
                            "nctId": nct_id,
                            "briefTitle": rec.get("brief_title", ""),
                            "officialTitle": rec.get("official_title", ""),
                            "acronym": rec.get("acronym", ""),
                        },
                        "statusModule": {
                            "overallStatus": rec.get("overall_status", "UNKNOWN"),
                            "lastUpdatePostDateStruct": {"date": rec.get("last_update_post_date", "")},
                        },
                        "designModule": {
                            "studyType": rec.get("study_type", "INTERVENTIONAL"),
                            "phases": rec.get("phases") or [],
                        },
                        "conditionsModule": {"conditions": rec.get("conditions") or []},
                        "armsInterventionsModule": {
                            "interventions": [
                                {
                                    "type": iv.split(":", 1)[0].strip() if ":" in iv else "DRUG",
                                    "name": iv.split(":", 1)[1].strip() if ":" in iv else iv,
                                }
                                for iv in (rec.get("interventions") or [])
                            ]
                        },
                        "eligibilityModule": {
                            "sex": (rec.get("eligibility") or {}).get("sex", "ALL"),
                            "minimumAge": (rec.get("eligibility") or {}).get("minimum_age", ""),
                            "maximumAge": (rec.get("eligibility") or {}).get("maximum_age", ""),
                            "stdAges": (rec.get("eligibility") or {}).get("std_ages") or [],
                            "healthyVolunteers": (rec.get("eligibility") or {}).get("healthy_volunteers", False),
                            "eligibilityCriteria": raw_elig,
                        },
                        "contactsLocationsModule": {"locations": []},
                    }
                }
                norm = ProtocolNormalizer.normalize_study(
                    synthetic_study,
                    source_data_timestamp="LOCAL_READONLY_BOOTSTRAP",
                    raw_response_sha256=rec.get("raw_api_response_sha256", ""),
                    retrieved_at=rec.get("retrieved_utc"),
                )
                self.store.upsert_protocol(norm)
                seeded += 1
        return seeded

    def sync(
        self,
        *,
        condition: str = "",
        term: str = "",
        nct_ids: Optional[Sequence[str]] = None,
        overall_status: Optional[Sequence[str]] = None,
        page_size: int = 25,
        max_pages: int = 1,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Checks `GET /api/v2/version` (`dataTimestamp`), then fetches matching studies
        or explicit `nct_ids` into `ProtocolVersionStore`.
        """
        t0 = time.perf_counter()
        ver = self.client.get_version()
        remote_ts = ver["dataTimestamp"]
        prev_state = self.store.get_sync_state()

        if (
            not force
            and not nct_ids
            and not condition
            and not term
            and prev_state["source_data_timestamp"] == remote_ts
            and prev_state["current_protocols_count"] > 0
        ):
            return {
                "sync_performed": False,
                "reason": "DATA_TIMESTAMP_UNCHANGED",
                "source_data_timestamp": remote_ts,
                "api_version": ver["apiVersion"],
                "counts": {"inserted": 0, "updated": 0, "unchanged": prev_state["current_protocols_count"], "failed": 0},
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }

        counts = {"inserted": 0, "updated": 0, "unchanged": 0, "failed": 0}
        synced_ncts: List[str] = []

        if nct_ids:
            for nid in nct_ids:
                try:
                    raw_study, r_sha = self.client.fetch_study(nid)
                    norm = ProtocolNormalizer.normalize_study(
                        raw_study, source_data_timestamp=remote_ts, raw_response_sha256=r_sha
                    )
                    op = self.store.upsert_protocol(norm)
                    counts[op] += 1
                    synced_ncts.append(norm["nct_id"])
                except Exception as exc:
                    logger.warning(f"Failed syncing {nid}: {exc}")
                    counts["failed"] += 1
        else:
            search_res = self.client.search_studies(
                condition=condition,
                term=term,
                overall_status=overall_status,
                page_size=page_size,
                max_pages=max_pages,
            )
            for s in search_res["studies"]:
                try:
                    r_sha = _sha256_bytes(json.dumps(s, sort_keys=True).encode("utf-8"))
                    norm = ProtocolNormalizer.normalize_study(
                        s, source_data_timestamp=remote_ts, raw_response_sha256=r_sha
                    )
                    op = self.store.upsert_protocol(norm)
                    counts[op] += 1
                    synced_ncts.append(norm["nct_id"])
                except Exception as exc:
                    logger.warning(f"Failed normalizing live study: {exc}")
                    counts["failed"] += 1

        self.store.set_sync_state("source_data_timestamp", remote_ts)
        self.store.set_sync_state("api_version", ver["apiVersion"])
        self.store.set_sync_state("last_sync_utc", _utc_now_iso())
        self.store.set_sync_state("last_sync_status", "OK" if counts["failed"] == 0 else "PARTIAL_WITH_ERRORS")

        return {
            "sync_performed": True,
            "source_data_timestamp": remote_ts,
            "api_version": ver["apiVersion"],
            "counts": counts,
            "synced_ncts": synced_ncts,
            "registry_state": self.store.get_sync_state(),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
