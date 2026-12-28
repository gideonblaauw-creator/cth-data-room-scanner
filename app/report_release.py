"""
app/report_release.py
CTH human review gate before founders may open generated reports.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from rq.job import Job

from scanner import config

META_RELEASE_STATUS = "report_release_status"
META_RELEASED_AT = "report_released_at"
META_RELEASED_BY = "report_released_by"

STATUS_PENDING = "pending"
STATUS_RELEASED = "released"


def require_report_release() -> bool:
    return config.DATAROOM_REQUIRE_REPORT_RELEASE


def is_report_released(job: Job) -> bool:
    if not require_report_release():
        return True
    meta = job.meta or {}
    status = meta.get(META_RELEASE_STATUS)
    if status == STATUS_RELEASED:
        return True
    if status is None and job.is_finished:
        return False
    return status == STATUS_RELEASED


def mark_scan_awaiting_review(job: Job) -> None:
    """Call when scan output is ready but founders must not see it yet."""
    if job is None:
        return
    job.meta = job.meta or {}
    if require_report_release():
        job.meta[META_RELEASE_STATUS] = STATUS_PENDING
    else:
        job.meta[META_RELEASE_STATUS] = STATUS_RELEASED
        job.meta[META_RELEASED_AT] = datetime.now(timezone.utc).isoformat()
        job.meta[META_RELEASED_BY] = "auto"
    job.save_meta()


def release_report_for_job(job: Job, *, reviewer: str) -> dict[str, Any]:
    reviewer_id = (reviewer or "").strip()
    if not reviewer_id:
        raise ValueError("reviewer identity required")
    job.meta = job.meta or {}
    job.meta[META_RELEASE_STATUS] = STATUS_RELEASED
    job.meta[META_RELEASED_AT] = datetime.now(timezone.utc).isoformat()
    job.meta[META_RELEASED_BY] = reviewer_id
    job.save_meta()
    from app.growth_desk.sync import on_review_released, recommendation_from_job

    on_review_released(job, recommendation=recommendation_from_job(job))
    from app.founder_share import share_report_with_founder_on_release

    share_report_with_founder_on_release(job)
    return {
        "status": STATUS_RELEASED,
        "released_at": job.meta[META_RELEASED_AT],
        "released_by": reviewer_id,
    }