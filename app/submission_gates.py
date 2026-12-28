"""
Submission legal gates: Ley 1581 authorization, NDA hold, and API validation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from rq.job import Job

from app.privacy_consent import (
    authorization_error,
    build_privacy_fields,
    has_recorded_authorization,
    parse_checkbox,
    validate_privacy_authorization,
)
from scanner import config

META_SCAN_HOLD = "scan_hold"
SCAN_HOLD_NDA = "nda_pending"
META_NDA_CONFIRMED_AT = "nda_confirmed_at"
META_NDA_CONFIRMED_BY = "nda_confirmed_by"


def validate_submission_authorization(
    form: Mapping[str, str],
    *,
    ui_lang: str,
) -> str | None:
    """Form POST validation for privacy authorization (independent of Growth desk logging)."""
    return validate_privacy_authorization(form, ui_lang=ui_lang)


def validate_api_submission_payload(data: Mapping[str, Any]) -> str | None:
    """
    Validate programmatic submissions (JSON). Returns an error string or None.
    """
    if not config.privacy_authorization_required():
        return None
    if not config.privacy_notice_configured():
        return "Privacy notice is not configured."
    if data.get("privacy_authorization_at"):
        return None
    if parse_checkbox(str(data.get("privacy_consent") or "")):
        return None
    return authorization_error("en")


def build_api_privacy_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    merged = {
        "privacy_consent": "1" if data.get("privacy_authorization_at") else data.get("privacy_consent"),
        "marketing_consent": data.get("marketing_consent"),
    }
    return build_privacy_fields(merged)


def nda_gate_active() -> bool:
    return config.nda_gate_enabled()


def submission_nda_confirmed(submission: Mapping[str, Any] | None) -> bool:
    if not submission:
        return False
    return bool((submission.get(META_NDA_CONFIRMED_AT) or "").strip())


def worker_hold_for_nda(job: Job) -> bool:
    if not nda_gate_active():
        return False
    submission = (job.meta or {}).get("submission") or {}
    return not submission_nda_confirmed(submission)


def mark_worker_nda_hold(job: Job) -> dict[str, str]:
    job.meta = job.meta or {}
    job.meta[META_SCAN_HOLD] = SCAN_HOLD_NDA
    job.save_meta()
    return {"scan_state": "awaiting_nda_confirmation"}


def scan_hold_status_key(job: Job) -> str | None:
    hold = (job.meta or {}).get(META_SCAN_HOLD)
    if hold == SCAN_HOLD_NDA:
        return "awaiting_nda"
    return None


def confirm_nda_for_job(job: Job, *, reviewer: str) -> dict[str, Any]:
    reviewer_id = (reviewer or "").strip()
    if not reviewer_id:
        raise ValueError("reviewer identity required")
    job.meta = job.meta or {}
    submission = dict(job.meta.get("submission") or {})
    when = datetime.now(timezone.utc).isoformat()
    submission[META_NDA_CONFIRMED_AT] = when
    submission[META_NDA_CONFIRMED_BY] = reviewer_id
    job.meta["submission"] = submission
    job.meta.pop(META_SCAN_HOLD, None)
    job.save_meta()
    return {
        "nda_confirmed_at": when,
        "nda_confirmed_by": reviewer_id,
    }


def _submission_with_stored_authorization(job: Job) -> dict[str, Any]:
    submission = dict((job.meta or {}).get("submission") or {})
    if has_recorded_authorization(submission):
        return submission
    from redis import Redis

    from app.privacy_authorization_store import load_authorization_record
    from app.submission_meta import merge_submission_on_job

    stored = load_authorization_record(Redis.from_url(config.REDIS_URL), job.id)
    if not stored or not has_recorded_authorization(stored):
        return submission
    merge = {
        k: stored[k]
        for k in (
            "privacy_authorization_at",
            "privacy_notice_version",
            "marketing_consent",
        )
        if stored.get(k) is not None
    }
    return merge_submission_on_job(job, merge)


def assert_recorded_privacy_or_raise(job: Job) -> None:
    if not config.privacy_authorization_required():
        return
    from redis import Redis

    from app.privacy_authorization_store import load_authorization_record

    stored = load_authorization_record(Redis.from_url(config.REDIS_URL), job.id)
    if not stored or not has_recorded_authorization(stored):
        raise ValueError(
            "privacy authorization required but durable authorization record missing"
        )
    submission = _submission_with_stored_authorization(job)
    if not has_recorded_authorization(submission):
        raise ValueError("privacy authorization required but not recorded")