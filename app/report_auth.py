"""
app/report_auth.py
Email verification and CTH reviewer auth for confidential report access.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timezone
from typing import Any

from flask import Request, session
from rq.job import Job

from app.report_release import is_report_released
from scanner import config

logger = logging.getLogger(__name__)

ROLE_FOUNDER = "founder"
ROLE_CTH = "cth"

_SESSION_AUTH_KEY = "dataroom_report_auth"
_OTP_PREFIX = "cth:report_otp:"
_OTP_COOLDOWN_PREFIX = "cth:report_otp_cooldown:"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ReportAccessNotConfigured(RuntimeError):
    """Raised when inline reports are enabled without auth secrets in production."""


def report_auth_disabled() -> bool:
    raw = getattr(config, "DATAROOM_REPORT_AUTH_DISABLED", False)
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def report_access_configured() -> bool:
    if report_auth_disabled():
        return False
    return bool(config.DATAROOM_REPORT_ACCESS_SECRET)


def assert_report_access_ready() -> None:
    """Fail closed when production serves inline reports without auth configuration."""
    if report_auth_disabled():
        return
    if not config.DATAROOM_SERVE_REPORT_INLINE:
        return
    if not config.is_production():
        return
    if not config.DATAROOM_REPORT_ACCESS_SECRET:
        raise ReportAccessNotConfigured(
            "DATAROOM_REPORT_ACCESS_SECRET must be set when DATAROOM_ENV=production "
            "and DATAROOM_SERVE_REPORT_INLINE=true"
        )
    if config.DATAROOM_REQUIRE_REPORT_RELEASE and not _cth_reviewer_emails() and not config.DATAROOM_CTH_REVIEWER_TOKEN:
        raise ReportAccessNotConfigured(
            "Set DATAROOM_CTH_REVIEWER_TOKEN and/or DATAROOM_CTH_REVIEWER_EMAILS when "
            "DATAROOM_REQUIRE_REPORT_RELEASE=true in production"
        )


def flask_secret_bytes() -> bytes:
    secret = config.DATAROOM_REPORT_ACCESS_SECRET
    if secret:
        return secret.encode("utf-8")
    if config.is_production() and not report_auth_disabled():
        raise ReportAccessNotConfigured(
            "DATAROOM_REPORT_ACCESS_SECRET is required in production"
        )
    return b"dev-insecure-report-session-key"


def _normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def _cth_reviewer_emails() -> set[str]:
    raw = config.DATAROOM_CTH_REVIEWER_EMAILS or ""
    return {_normalize_email(part) for part in raw.split(",") if part.strip()}


def submitter_email(job: Job) -> str | None:
    submission = (job.meta or {}).get("submission") or {}
    email = _normalize_email(str(submission.get("email") or ""))
    if email and _EMAIL_RE.match(email):
        return email
    contact = str(submission.get("contact") or "").strip()
    if "@" in contact:
        contact_email = _normalize_email(contact)
        if _EMAIL_RE.match(contact_email):
            return contact_email
    return None


def _otp_redis_key(job_id: str, email: str) -> str:
    digest = hashlib.sha256(f"{job_id}:{email}".encode()).hexdigest()[:32]
    return f"{_OTP_PREFIX}{digest}"


def _otp_cooldown_key(job_id: str, email: str) -> str:
    digest = hashlib.sha256(f"{job_id}:{email}:cd".encode()).hexdigest()[:32]
    return f"{_OTP_COOLDOWN_PREFIX}{digest}"


def generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def store_otp(redis_conn, job_id: str, email: str, code: str) -> None:
    redis_conn.setex(
        _otp_redis_key(job_id, email),
        config.DATAROOM_OTP_TTL_SECONDS,
        code.encode("utf-8"),
    )
    redis_conn.setex(
        _otp_cooldown_key(job_id, email),
        config.DATAROOM_OTP_RESEND_COOLDOWN_SECONDS,
        b"1",
    )


def otp_resend_allowed(redis_conn, job_id: str, email: str) -> bool:
    return redis_conn.get(_otp_cooldown_key(job_id, email)) is None


def verify_otp(redis_conn, job_id: str, email: str, code: str) -> bool:
    key = _otp_redis_key(job_id, email)
    stored = redis_conn.get(key)
    if stored is None:
        return False
    expected = stored.decode() if isinstance(stored, bytes) else str(stored)
    if not secrets.compare_digest(expected.strip(), (code or "").strip()):
        return False
    redis_conn.delete(key)
    return True


def _session_bucket() -> dict[str, Any]:
    bucket = session.get(_SESSION_AUTH_KEY)
    if not isinstance(bucket, dict):
        bucket = {}
        session[_SESSION_AUTH_KEY] = bucket
    return bucket


def grant_job_access(
    job_id: str,
    *,
    role: str,
    email: str,
    ttl_seconds: int | None = None,
) -> None:
    ttl = ttl_seconds or config.DATAROOM_SESSION_TTL_SECONDS
    bucket = _session_bucket()
    bucket[job_id] = {
        "role": role,
        "email": _normalize_email(email),
        "exp": int(datetime.now(timezone.utc).timestamp()) + ttl,
    }
    session.modified = True


def _job_access_record(job_id: str) -> dict[str, Any] | None:
    bucket = session.get(_SESSION_AUTH_KEY)
    if not isinstance(bucket, dict):
        return None
    record = bucket.get(job_id)
    if not isinstance(record, dict):
        return None
    exp = int(record.get("exp") or 0)
    if exp and exp < int(datetime.now(timezone.utc).timestamp()):
        bucket.pop(job_id, None)
        session.modified = True
        return None
    return record


def session_role_for_job(job_id: str) -> str | None:
    record = _job_access_record(job_id)
    if not record:
        return None
    role = str(record.get("role") or "").strip()
    return role or None


def verify_cth_shared_token(token: str | None) -> bool:
    expected = (config.DATAROOM_CTH_REVIEWER_TOKEN or "").strip()
    supplied = (token or "").strip()
    if not expected or not supplied:
        return False
    return secrets.compare_digest(expected, supplied)


def verify_cth_bearer(request: Request) -> bool:
    auth = request.headers.get("Authorization") or ""
    prefix = "Bearer "
    if not auth.startswith(prefix):
        return False
    return verify_cth_shared_token(auth[len(prefix) :].strip())


def is_cth_reviewer_email(email: str) -> bool:
    normalized = _normalize_email(email)
    allow = _cth_reviewer_emails()
    if not allow:
        return False
    return normalized in allow


def authenticate_founder_otp(
    redis_conn,
    job: Job,
    *,
    job_id: str,
    email: str,
    code: str,
) -> tuple[bool, str | None]:
    submitter = submitter_email(job)
    normalized = _normalize_email(email)
    if not submitter:
        return False, "No submitter email on file for this job."
    if normalized != submitter:
        return False, "That email does not match this submission."
    if not verify_otp(redis_conn, job_id, normalized, code):
        return False, "Invalid or expired code."
    grant_job_access(job_id, role=ROLE_FOUNDER, email=normalized)
    return True, None


def authenticate_cth_otp(
    redis_conn,
    *,
    job_id: str,
    email: str,
    code: str,
) -> tuple[bool, str | None]:
    normalized = _normalize_email(email)
    if not is_cth_reviewer_email(normalized):
        return False, "That email is not authorized for CTH review."
    if not verify_otp(redis_conn, job_id, normalized, code):
        return False, "Invalid or expired code."
    grant_job_access(job_id, role=ROLE_CTH, email=normalized)
    return True, None


def authenticate_cth_token(*, job_id: str, token: str) -> tuple[bool, str | None]:
    if not verify_cth_shared_token(token):
        return False, "Invalid reviewer token."
    grant_job_access(job_id, role=ROLE_CTH, email="cth-reviewer-token")
    return True, None


def cth_identity_from_request(request: Request, job_id: str) -> str | None:
    if verify_cth_bearer(request):
        return "bearer-token"
    record = _job_access_record(job_id)
    if record and record.get("role") == ROLE_CTH:
        return str(record.get("email") or "cth-session")
    return None


def may_view_report(job: Job, job_id: str) -> bool:
    """Identity-bound access check (no-op when auth is disabled)."""
    if report_auth_disabled() or not report_access_configured():
        if not config.DATAROOM_SERVE_REPORT_INLINE:
            return False
        return is_report_released(job)
    role = session_role_for_job(job_id)
    if role == ROLE_CTH:
        return True
    if role == ROLE_FOUNDER:
        return is_report_released(job)
    return False


def may_view_report_link(job: Job, job_id: str) -> bool:
    return may_view_report(job, job_id)


def report_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return response


def mask_email_for_auth_prompt(email: str) -> str:
    text = _normalize_email(email)
    if "@" not in text:
        return "***"
    local, _, domain = text.partition("@")
    if len(local) <= 1:
        masked_local = "*"
    else:
        masked_local = f"{local[0]}***"
    return f"{masked_local}@{domain}"