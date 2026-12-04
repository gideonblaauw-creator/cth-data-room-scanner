"""
app/tasks.py
RQ worker task — runs the scan pipeline asynchronously.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from redis import Redis
from rq import get_current_job

from app.agent import (
    META_AGENT_DISPATCHED_AT,
    dispatch_agent_scan,
    is_agent_mode,
    mark_agent_job_failed,
    mark_job_awaiting_agent,
    sanitize_agent_error,
)
from app.notify import format_worker_error, notify_job_failed, notify_job_finished
from app.submission_files import job_upload_dir, signed_file_refs
from app.validation import legacy_contact_display
from scanner.config import REDIS_URL
from scanner.runner import ScanRequest, run_scan

logger = logging.getLogger(__name__)


def run_scan_job(
    drive_url: str,
    company_name: str,
    lang: str = "es",
    context_notes: str = "",
    contact: str = "",
    full_name: str = "",
    email: str = "",
    phone: str = "",
    source_mode: str = "drive",
) -> dict[str, Any]:
    """Enqueue target for RQ worker."""
    job = get_current_job()
    job_id = job.id if job else ""

    combined_contact = legacy_contact_display(
        full_name=full_name,
        email=email,
        phone=phone,
        contact=contact,
    )
    founder_share_email = email or (contact if "@" in (contact or "") else "")

    if is_agent_mode():
        return _run_agent_scan_job(
            job,
            drive_url=drive_url,
            company_name=company_name,
            lang=lang,
            context_notes=context_notes,
            contact=combined_contact,
            full_name=full_name,
            email=email,
            phone=phone,
            source_mode=source_mode,
            job_id=job_id,
        )

    upload_dir = None
    if source_mode == "upload":
        upload_dir = str(job_upload_dir(job_id))

    req = ScanRequest(
        drive_url_or_id=drive_url,
        company_name=company_name,
        lang=lang,
        context_notes=context_notes,
        contact=founder_share_email or combined_contact,
        local_upload_dir=upload_dir,
        upload_job_id=job_id if source_mode == "upload" else None,
    )
    try:
        result = run_scan(req)
        logger.info(result.summary())
        from scanner.report_share import ReportShareResult

        share_note = None
        if result.share_warnings:
            share_note = ReportShareResult(
                warnings=result.share_warnings
            ).status_note(lang=lang)

        payload = {
            "summary": result.summary(),
            "company_name": result.company_name,
            "slug": result.slug,
            "overall_score": result.overall_score,
            "recommendation": result.recommendation,
            "html_path": result.html_path,
            "pdf_path": result.pdf_path,
            "drive_folder_url": result.drive_folder_url,
            "report_url": result.report_url or result.drive_folder_url,
            "errors": result.errors,
        }
        job = get_current_job()
        if job:
            job.meta = job.meta or {}
            if result.report_url:
                job.meta["report_url"] = result.report_url
            if share_note:
                job.meta["share_status_note"] = share_note
            job.save_meta()
        notify_job_finished(
            company_name=result.company_name,
            job_id=job_id,
            overall_score=result.overall_score,
            recommendation=result.recommendation,
            drive_folder_url=result.drive_folder_url,
            summary=result.summary(),
        )
        return payload
    except Exception as exc:
        notify_job_failed(
            company_name=company_name,
            job_id=job_id,
            drive_url=drive_url,
            error_line=format_worker_error(exc),
        )
        raise


def sweep_agent_timeout_jobs() -> int:
    """RQ-scheduler/cron entrypoint — fail overdue awaiting-agent jobs."""
    redis_conn = Redis.from_url(REDIS_URL)
    from app.agent import sweep_agent_timeouts

    return sweep_agent_timeouts(redis_conn)


def _run_agent_scan_job(
    job,
    *,
    drive_url: str,
    company_name: str,
    lang: str,
    context_notes: str,
    contact: str,
    full_name: str,
    email: str,
    phone: str,
    source_mode: str,
    job_id: str,
) -> dict[str, Any]:
    if not job:
        raise RuntimeError("Agent mode requires an active RQ job context")

    redis_conn = Redis.from_url(REDIS_URL)

    uploaded_payload: list[dict] = []
    upload_folder_id = None
    if source_mode == "upload":
        upload_folder_id = f"upload:{job_id}"
        from pathlib import Path

        saved = []
        upload_path = job_upload_dir(job_id)
        for path in sorted(upload_path.iterdir()):
            if path.is_file():
                saved.append(
                    {
                        "name": path.name,
                        "size_bytes": path.stat().st_size,
                        "mime_type": "application/octet-stream",
                    }
                )
        uploaded_payload = signed_file_refs(job_id, saved)

    job.meta = job.meta or {}
    job.meta.update(
        {
            META_AGENT_DISPATCHED_AT: time.time(),
            "submission": {
                "company_name": company_name,
                "contact": contact,
                "full_name": full_name,
                "email": email,
                "phone": phone,
                "drive_url": drive_url,
                "lang": lang,
                "context_notes": context_notes,
                "source_mode": source_mode,
                "upload_folder_id": upload_folder_id,
                "uploaded_files": uploaded_payload,
            },
        }
    )
    job.save_meta()

    try:
        dispatch_agent_scan(
            submission_id=job_id,
            company=company_name,
            contact=contact,
            drive_url=drive_url,
            lang=lang,
            context_notes=context_notes,
            full_name=full_name,
            email=email,
            phone=phone,
            source=source_mode,
            uploaded_files=uploaded_payload,
        )
    except Exception as exc:
        err_line = sanitize_agent_error(format_worker_error(exc))
        mark_agent_job_failed(job, err_line, redis_conn, job_id=job_id)
        notify_job_failed(
            company_name=company_name,
            job_id=job_id,
            drive_url=drive_url,
            error_line=err_line,
        )
        raise RuntimeError(err_line) from exc

    return mark_job_awaiting_agent(job, redis_conn)