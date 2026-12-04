"""
app/tasks.py
RQ worker task — runs the scan pipeline asynchronously.
"""

from __future__ import annotations

import logging
from typing import Any

from rq import get_current_job

from app.notify import format_worker_error, notify_job_failed, notify_job_finished
from scanner.runner import ScanRequest, run_scan

logger = logging.getLogger(__name__)


def run_scan_job(
    drive_url: str,
    company_name: str,
    lang: str = "es",
    context_notes: str = "",
) -> dict[str, Any]:
    """Enqueue target for RQ worker."""
    job = get_current_job()
    job_id = job.id if job else ""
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
