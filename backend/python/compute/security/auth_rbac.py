"""
Authentication, Scoped Session Tokens, and Role-Based Access Control (RBAC).

Implements Workstream N security controls:
- HMAC-SHA256 signed bearer tokens (`persephone_tok.<payload_b64>.<sig_b64>`)
- Explicit roles: `researcher`, `clinician_reviewer`, `admin`
- Case-level scope enforcement (`*` or explicit case IDs)
- Ephemeral CSPRNG secret when `PERSEPHONE_AUTH_SECRET` is unset (zero hardcoded secrets)
- Strict production mode (`PERSEPHONE_REQUIRE_AUTH=1`) vs local loopback workstation mode
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from enum import Enum
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Iterable, List, Optional, Set


class Role(str, Enum):
    RESEARCHER = "researcher"
    CLINICIAN_REVIEWER = "clinician_reviewer"
    ADMIN = "admin"


ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    Role.RESEARCHER.value: {
        "health:read",
        "compute:execute",
        "cases:read",
        "cases:write",
        "cases:delete_own",
        "benchmarks:read",
        "audit:read",
    },
    Role.CLINICIAN_REVIEWER.value: {
        "health:read",
        "compute:execute",
        "cases:read",
        "clinician:review",
        "benchmarks:read",
        "audit:read",
    },
    Role.ADMIN.value: {
        "health:read",
        "compute:execute",
        "cases:read",
        "cases:write",
        "cases:delete",
        "cases:delete_own",
        "clinician:review",
        "benchmarks:read",
        "audit:read",
        "security:admin",
    },
}


@dataclass(frozen=True)
class AccessDecision:
    allowed: bool
    status_code: int
    actor_id: str
    role: str
    case_scopes: List[str]
    reason: str
    authenticated: bool


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(txt: str) -> bytes:
    pad = "=" * ((4 - (len(txt) % 4)) % 4)
    return base64.urlsafe_b64decode((txt + pad).encode("ascii"))


class SecurityTokenManager:
    """Issues, verifies, and revokes HMAC-SHA256 bearer session tokens."""

    _EPHEMERAL_SECRET: bytes = secrets.token_bytes(32)
    _REVOKED_JTIS: Set[str] = set()

    @classmethod
    def _secret(cls) -> bytes:
        env_secret = os.getenv("PERSEPHONE_AUTH_SECRET", "").strip()
        if env_secret:
            return env_secret.encode("utf-8")
        secret_file = os.getenv("PERSEPHONE_AUTH_SECRET_FILE", "").strip()
        if secret_file:
            p = Path(secret_file)
            try:
                if p.is_file():
                    val = p.read_text(encoding="utf-8").strip()
                    if val:
                        return val.encode("utf-8")
                p.parent.mkdir(parents=True, exist_ok=True)
                generated = secrets.token_hex(32)
                p.write_text(generated + "\n", encoding="utf-8")
                try:
                    os.chmod(p, 0o640)
                except OSError:
                    pass
                return generated.encode("utf-8")
            except OSError:
                pass
        return cls._EPHEMERAL_SECRET

    @classmethod
    def issue_token(
        cls,
        actor_id: str,
        role: str = Role.RESEARCHER.value,
        case_scopes: Optional[Iterable[str]] = None,
        ttl_seconds: int = 3600,
    ) -> Dict[str, Any]:
        if not actor_id or not str(actor_id).strip():
            raise ValueError("actor_id is required to issue a session token.")
        if role not in ROLE_PERMISSIONS:
            raise ValueError(f"Unsupported RBAC role '{role}'. Expected one of {sorted(ROLE_PERMISSIONS)}.")
        if ttl_seconds < 10 or ttl_seconds > 86400 * 7:
            raise ValueError("ttl_seconds must be between 10 seconds and 7 days.")

        now = int(time.time())
        jti = secrets.token_hex(12)
        scopes = list(case_scopes) if case_scopes is not None else ["*"]
        payload = {
            "sub": str(actor_id).strip(),
            "role": role,
            "scopes": scopes,
            "iat": now,
            "exp": now + int(ttl_seconds),
            "jti": jti,
        }
        payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        payload_b64 = _b64u_encode(payload_bytes)
        sig = hmac.new(cls._secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        token = f"persephone_tok.{payload_b64}.{_b64u_encode(sig)}"
        return {
            "token": token,
            "actor_id": payload["sub"],
            "role": role,
            "scopes": scopes,
            "expires_at_epoch": payload["exp"],
            "jti": jti,
        }

    @classmethod
    def revoke_jti(cls, jti: str) -> None:
        if jti:
            cls._REVOKED_JTIS.add(jti)

    @classmethod
    def verify_token(cls, token: str) -> Dict[str, Any]:
        if not token or not token.startswith("persephone_tok."):
            raise ValueError("Malformed session token prefix.")
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed session token structure.")
        _, payload_b64, sig_b64 = parts
        expected_sig = hmac.new(cls._secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        try:
            provided_sig = _b64u_decode(sig_b64)
        except Exception as exc:
            raise ValueError("Invalid base64 signature in session token.") from exc

        if not hmac.compare_digest(expected_sig, provided_sig):
            raise ValueError("Session token signature verification failed.")

        try:
            payload = json.loads(_b64u_decode(payload_b64).decode("utf-8"))
        except Exception as exc:
            raise ValueError("Invalid token payload JSON.") from exc

        now = int(time.time())
        if int(payload.get("exp", 0)) < now:
            raise ValueError("Session token has expired.")
        if payload.get("jti") in cls._REVOKED_JTIS:
            raise ValueError("Session token has been revoked.")
        if payload.get("role") not in ROLE_PERMISSIONS:
            raise ValueError("Session token carries an unrecognized role.")
        return payload


def required_permission_for_route(method: str, path: str) -> str:
    if path in ("/health", "/security/status"):
        return "health:read"
    if path == "/cases" and method == "GET":
        return "cases:read"
    if path == "/cases/get":
        return "cases:read"
    if path == "/cases/save":
        return "cases:write"
    if path == "/cases/delete":
        return "cases:delete"
    if path == "/security/token":
        return "security:admin"
    if path.startswith("/validation/"):
        return "benchmarks:read"
    return "compute:execute"


def check_request_access(
    method: str,
    path: str,
    auth_header: Optional[str],
    client_ip: str = "127.0.0.1",
    requested_case_id: Optional[str] = None,
) -> AccessDecision:
    """
    Evaluates authentication & RBAC for an incoming SCR request.
    - Public liveness `/health` is always readable.
    - Any request carrying `Authorization: Bearer ...` is cryptographically verified and RBAC-checked.
    - When `PERSEPHONE_REQUIRE_AUTH=1`, unauthenticated requests (except `/health`) are rejected (`401`).
    - When `PERSEPHONE_REQUIRE_AUTH!=1` AND the request originates on loopback (`127.0.0.1`/`::1`),
      local workstation access is granted under audit principal `local-loopback-dev`.
    """
    if path == "/health":
        return AccessDecision(True, 200, "public-healthcheck", Role.RESEARCHER.value, ["*"], "OK", False)

    strict_auth = os.getenv("PERSEPHONE_REQUIRE_AUTH", "0").strip() in ("1", "true", "TRUE", "yes")
    perm = required_permission_for_route(method, path)

    if auth_header and auth_header.strip():
        hdr = auth_header.strip()
        if not hdr.lower().startswith("bearer "):
            return AccessDecision(False, 401, "anonymous", "none", [], "Authorization header must use Bearer scheme.", False)
        raw_tok = hdr[7:].strip()
        try:
            claims = SecurityTokenManager.verify_token(raw_tok)
        except ValueError as err:
            return AccessDecision(False, 401, "anonymous", "none", [], str(err), False)

        role = claims["role"]
        actor = claims["sub"]
        scopes = list(claims.get("scopes") or [])
        allowed_perms = ROLE_PERMISSIONS.get(role, set())
        if perm not in allowed_perms:
            return AccessDecision(
                False,
                403,
                actor,
                role,
                scopes,
                f"Role '{role}' does not hold required permission '{perm}' for {method} {path}.",
                True,
            )
        if requested_case_id and "*" not in scopes and requested_case_id not in scopes:
            return AccessDecision(
                False,
                403,
                actor,
                role,
                scopes,
                f"Principal '{actor}' is not scoped to case '{requested_case_id}'.",
                True,
            )
        return AccessDecision(True, 200, actor, role, scopes, "OK", True)

    if strict_auth:
        return AccessDecision(
            False,
            401,
            "anonymous",
            "none",
            [],
            "Authentication required (PERSEPHONE_REQUIRE_AUTH=1). Supply Authorization: Bearer <token>.",
            False,
        )

    is_loopback = client_ip in ("127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1")
    if not is_loopback:
        return AccessDecision(
            False,
            401,
            "remote-unauthenticated",
            "none",
            [],
            "Unauthenticated non-loopback access denied.",
            False,
        )

    return AccessDecision(
        True,
        200,
        "local-loopback-dev",
        Role.ADMIN.value,
        ["*"],
        "Local loopback workstation session",
        False,
    )
