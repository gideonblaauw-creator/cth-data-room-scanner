"""
app/tasks.py
RQ worker task — runs the scan pipeline asynchronously.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from rq import get_current_job

from app.agent import (
    dispatch_agent_scan,
    is_agent_mode,
    sanitize_agent_error,
    wait_for_agent_callback,
)
from app.notify import format_worker_error, notify_job_failed, notify_job_finished
from scanner.runner import ScanRequest, run_scan

logger = logging.getLogger(__name__)


def run_scan_job(
    drive_url: str,
    company_name: str,
    lang: str = "es",
    context_notes: str = "",
    contact: str = "",
) -> dict[str, Any]:
    """Enqueue target for RQ worker."""
    job = get_current_job()
    job_id = job.id if job else ""

    if is_agent_mode():
        return _run_agent_scan_job(
            job,
            drive_url=drive_url,
            company_name=company_name,
            lang=lang,
            context_notes=context_notes,
            contact=contact,
            job_id=job_id,
        )

    req = ScanRequest(
        drive_url_or_id=drive_url,
        company_name=company_name,
        lang=lang,
        context_notes=context_notes,
    )
    try:
        result = run_scan(req)
        logger.info(result.summary())
        payload = {
            "summary": result.summary(),
            "company_name": result.company_name,
            "slug": result.slug,
            "overall_score": result.overall_score,
            "recommendation": result.recommendation,
            "html_path": result.html_path,
            "pdf_path": result.pdf_path,
            "drive_folder_url": result.drive_folder_url,
            "errors": result.errors,
        }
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


def _run_agent_scan_job(
    job,
    *,
    drive_url: str,
    company_name: str,
    lang: str,
    context_notes: str,
    contact: str,
    job_id: str,
) -> dict[str, Any]:
    if not job:
        raise RuntimeError("Agent mode requires an active RQ job context")

    job.meta = job.meta or {}
    job.meta.update(
        {
            "agent_pending": True,
            "agent_dispatched_at": time.time(),
            "submission": {
                "company_name": company_name,
                "contact": contact,
                "drive_url": drive_url,
                "lang": lang,
                "context_notes": context_notes,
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
        )
    except Exception as exc:
        job.meta["agent_pending"] = False
        job.meta["error"] = sanitize_agent_error(format_worker_error(exc))
        job.meta["callback_processed"] = True
        job.save_meta()
        notify_job_failed(
            company_name=company_name,
            job_id=job_id,
            drive_url=drive_url,
            error_line=job.meta["error"],
        )
        raise RuntimeError(job.meta["error"]) from exc

    try:
        return wait_for_agent_callback(job)
    except Exception as exc:
        if not job.meta.get("callback_processed"):
            job.meta["error"] = sanitize_agent_error(format_worker_error(exc))
            job.meta["callback_processed"] = True
            job.meta["agent_pending"] = False
            job.save_meta()
            notify_job_failed(
                company_name=company_name,
                job_id=job_id,
                drive_url=drive_url,
                error_line=job.meta["error"],
            )
        raise