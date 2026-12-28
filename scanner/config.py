"""
scanner/config.py
Central configuration — all paths and IDs are env-driven, no hardcoded host paths.
"""

from __future__ import annotations

import os
from pathlib import Path

# Repo root (parent of scanner/)
REPO_ROOT = Path(__file__).resolve().parent.parent

# BeCaps calibration folder — READ-ONLY, never write
BECAPS_CALIBRATION_FOLDER_ID = "1sg4TlFoP2_YVYmDdxuacC3Gs4kpB0Bd_"

# Default CTH reports output folder
DEFAULT_REPORTS_FOLDER_ID = "1RvuoSvbm6SvbdCWU06Wa7jyfEniPmzbP"

OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", str(REPO_ROOT / "output")))
SKILLS_DIR = Path(os.getenv("SKILLS_DIR", str(REPO_ROOT / "skills")))
TEMPLATES_DIR = Path(os.getenv("TEMPLATES_DIR", str(REPO_ROOT / "templates")))

DRIVE_REPORTS_FOLDER_ID = os.getenv(
    "DRIVE_REPORTS_FOLDER_ID", DEFAULT_REPORTS_FOLDER_ID
)

# Google Drive API — service account JSON path (never commit the key)
GOOGLE_APPLICATION_CREDENTIALS = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")

# LLM for headless scoring (in-process mode only)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")

# AI execution mode: inprocess (default) or agent (external webhook + callback)
DATAROOM_AI_MODE = os.getenv("DATAROOM_AI_MODE", "inprocess").strip().lower()
DATAROOM_AGENT_WEBHOOK_URL = os.getenv("DATAROOM_AGENT_WEBHOOK_URL", "").strip()
DATAROOM_AGENT_WEBHOOK_SECRET = os.getenv("DATAROOM_AGENT_WEBHOOK_SECRET", "").strip()
DATAROOM_CALLBACK_TOKEN = os.getenv("DATAROOM_CALLBACK_TOKEN", "").strip()
DATAROOM_AGENT_TIMEOUT_MINUTES = int(os.getenv("DATAROOM_AGENT_TIMEOUT_MINUTES", "120"))
DATAROOM_PUBLIC_BASE_URL = os.getenv(
    "DATAROOM_PUBLIC_BASE_URL", "https://apps.cleantechhub.net"
).strip()
DATAROOM_SHARE_WITH_EMAIL = os.getenv("DATAROOM_SHARE_WITH_EMAIL", "").strip()
_DATAROOM_SHARE_WITH_FOUNDER_RAW = os.getenv("DATAROOM_SHARE_WITH_FOUNDER", "false")
DATAROOM_SHARE_WITH_FOUNDER = _DATAROOM_SHARE_WITH_FOUNDER_RAW.strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
_DATAROOM_SERVE_REPORT_INLINE_RAW = os.getenv("DATAROOM_SERVE_REPORT_INLINE", "true")
DATAROOM_SERVE_REPORT_INLINE = _DATAROOM_SERVE_REPORT_INLINE_RAW.strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Confidential report access (email OTP + CTH reviewer auth)
DATAROOM_REPORT_ACCESS_SECRET = os.getenv("DATAROOM_REPORT_ACCESS_SECRET", "").strip()
_DATAROOM_REPORT_AUTH_DISABLED_RAW = os.getenv("DATAROOM_REPORT_AUTH_DISABLED", "")
DATAROOM_REPORT_AUTH_DISABLED = _DATAROOM_REPORT_AUTH_DISABLED_RAW.strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
DATAROOM_CTH_REVIEWER_EMAILS = os.getenv("DATAROOM_CTH_REVIEWER_EMAILS", "").strip()
DATAROOM_CTH_REVIEWER_TOKEN = os.getenv("DATAROOM_CTH_REVIEWER_TOKEN", "").strip()
DATAROOM_OTP_TTL_SECONDS = int(os.getenv("DATAROOM_OTP_TTL_SECONDS", "900"))
DATAROOM_OTP_RESEND_COOLDOWN_SECONDS = int(
    os.getenv("DATAROOM_OTP_RESEND_COOLDOWN_SECONDS", "60")
)
DATAROOM_OTP_MAX_VERIFY_ATTEMPTS = int(
    os.getenv("DATAROOM_OTP_MAX_VERIFY_ATTEMPTS", "5")
)
DATAROOM_OTP_JOB_MAX_FAILED_ATTEMPTS = int(
    os.getenv("DATAROOM_OTP_JOB_MAX_FAILED_ATTEMPTS", "25")
)
DATAROOM_OTP_JOB_FAIL_WINDOW_SECONDS = int(
    os.getenv("DATAROOM_OTP_JOB_FAIL_WINDOW_SECONDS", str(3600))
)
DATAROOM_SESSION_TTL_SECONDS = int(os.getenv("DATAROOM_SESSION_TTL_SECONDS", str(24 * 3600)))
_DATAROOM_REQUIRE_REPORT_RELEASE_RAW = os.getenv(
    "DATAROOM_REQUIRE_REPORT_RELEASE", "true"
)
DATAROOM_REQUIRE_REPORT_RELEASE = _DATAROOM_REQUIRE_REPORT_RELEASE_RAW.strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
DATAROOM_AGENT_SWEEP_INTERVAL_SECONDS = int(
    os.getenv("DATAROOM_AGENT_SWEEP_INTERVAL_SECONDS", "300")
)

# HTTP app
APP_HOST = os.getenv("APP_HOST", "127.0.0.1")
APP_PORT = int(os.getenv("PORT", os.getenv("APP_PORT", "8080")))

_root = (os.getenv("APPLICATION_ROOT") or os.getenv("SCRIPT_NAME") or "").strip()
_root = _root.rstrip("/")
if _root and not _root.startswith("/"):
    _root = f"/{_root}"
APPLICATION_ROOT = _root

# Redis / RQ
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
RQ_QUEUE_NAME = os.getenv("RQ_QUEUE_NAME", "cth-scans")
AGENT_PENDING_JOBS_KEY = os.getenv("AGENT_PENDING_JOBS_KEY", "cth:agent:pending_jobs")

# Submission notifications (plain SMTP — no Resend)
NOTIFY_EMAIL = os.getenv("NOTIFY_EMAIL", "gideon.blaauw@cleantechhub.net")
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "").strip()
SMTP_STARTTLS = os.getenv("SMTP_STARTTLS", "true").lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# HTTP body size limit (Flask MAX_CONTENT_LENGTH — multipart form + files)
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(50 * 1024 * 1024)))

# Per-job dataroom file uploads (alternative to Drive folder link)
UPLOAD_DATA_DIR = Path(
    os.getenv("UPLOAD_DATA_DIR", str(OUTPUT_DIR / "uploads"))
)
MAX_UPLOAD_FILE_BYTES = int(
    os.getenv("MAX_UPLOAD_FILE_BYTES", str(25 * 1024 * 1024))
)
UPLOAD_URL_TTL_SECONDS = int(os.getenv("UPLOAD_URL_TTL_SECONDS", str(7 * 24 * 3600)))
UPLOAD_SIGNING_SECRET = os.getenv("UPLOAD_SIGNING_SECRET", "").strip()

DATAROOM_ENV = os.getenv("DATAROOM_ENV", "").strip().lower()
_DEV_UPLOAD_SIGNING_FALLBACK = "dev-insecure-upload-signing"

# Seller legal entity (report footer)
SELLER_LEGAL_NAME = os.getenv(
    "SELLER_LEGAL_NAME", "CLEANTECHHUB INTERNATIONAL S.L."
)


def assert_not_becaps_folder(folder_id: str, operation: str = "write") -> None:
    """Guard: BeCaps calibration folder is read-only."""
    if folder_id == BECAPS_CALIBRATION_FOLDER_ID:
        raise PermissionError(
            f"BeCaps calibration folder ({BECAPS_CALIBRATION_FOLDER_ID}) is "
            f"read-only — cannot {operation}."
        )


def ensure_output_dir() -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return OUTPUT_DIR


def is_production() -> bool:
    return DATAROOM_ENV == "production"


def upload_signing_configured() -> bool:
    return bool(UPLOAD_SIGNING_SECRET or DATAROOM_CALLBACK_TOKEN)


class UploadSigningNotConfiguredError(RuntimeError):
    """Raised when signed upload URLs cannot be issued safely."""


def upload_signing_secret_bytes() -> bytes:
    """
    HMAC secret for signed upload URLs.
    Production requires UPLOAD_SIGNING_SECRET or DATAROOM_CALLBACK_TOKEN.
    Dev/test may use an explicit insecure fallback.
    """
    secret = UPLOAD_SIGNING_SECRET or DATAROOM_CALLBACK_TOKEN
    if secret:
        return secret.encode("utf-8")
    if is_production():
        raise UploadSigningNotConfiguredError(
            "UPLOAD_SIGNING_SECRET or DATAROOM_CALLBACK_TOKEN must be set when "
            "DATAROOM_ENV=production"
        )
    return _DEV_UPLOAD_SIGNING_FALLBACK.encode("utf-8")


def assert_upload_signing_ready() -> None:
    """Call at app startup in production."""
    if is_production() and not upload_signing_configured():
        raise UploadSigningNotConfiguredError(
            "Upload signing is not configured for production "
            "(set UPLOAD_SIGNING_SECRET or DATAROOM_CALLBACK_TOKEN)"
        )
