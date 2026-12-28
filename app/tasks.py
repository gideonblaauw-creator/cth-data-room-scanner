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
from rq.job import Job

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
from app.submission_meta import build_submission_record, merge_submission_on_job, persist_submission_on_job
from app.validation import legacy_contact_display
from scanner.config import REDIS_URL
from scanner.runner import ScanRequest, run_scan

logger = logging.getLogger(__name__)


def _upload_file_names(job_id: str) -> list[str]:
    try:
        return sorted(
            p.name for p in job_upload_dir(job_id).iterdir() if p.is_file()
        )
    except Exception:
        return []


def _ensure_submission_meta(
    job,
    *,
    job_id: str,
    company_name: str,
    full_name: str,
    email: str,
    phone: str,
    contact: str,
    drive_url: str,
    lang: str,
    context_notes: str,
    source_mode: str,
) -> dict:
    """Ensure job.meta['submission'] exists (enqueue should have set it)."""
    if not job:
        return build_submission_record(
            company_name=company_name,
            full_name=full_name,
            email=email,
            phone=phone,
            contact=contact,
            drive_url=drive_url,
            lang=lang,
            context_notes=context_notes,
            source_mode=source_mode,
            upload_file_names=_upload_file_names(job_id) if source_mode == "upload" else [],
            upload_folder_id=f"upload:{job_id}" if source_mode == "upload" else None,
        )
    existing = (job.meta or {}).get("submission")
    if existing:
        if source_mode == "upload":
            names = _upload_file_names(job_id)
            if names and existing.get("upload_file_names") != names:
                return merge_submission_on_job(job, {"upload_file_names": names})
        return existing
    record = build_submission_record(
        company_name=company_name,
        full_name=full_name,
        email=email,
        phone=phone,
        contact=contact,
        drive_url=drive_url,
        lang=lang,
        context_notes=context_notes,
        source_mode=source_mode,
        upload_file_names=_upload_file_names(job_id) if source_mode == "upload" else [],
        upload_folder_id=f"upload:{job_id}" if source_mode == "upload" else None,
    )
    persist_submission_on_job(job, record)
    return record


def enqueue_scan_from_submission(queue, job: Job) -> Job:
    """Re-enqueue a scan after gates (e.g. NDA confirmation) using stored submission meta."""
    submission = (job.meta or {}).get("submission") or {}
    preserved_meta = dict(job.meta or {})
    job_timeout = job.timeout
    contact = legacy_contact_display(
        full_name=str(submission.get("full_name") or ""),
        email=str(submission.get("email") or ""),
        phone=str(submission.get("phone") or ""),
        contact=str(submission.get("contact") or ""),
    )
    try:
        job.delete()
    except Exception:
        logger.exception("Could not delete job %s before re-enqueue", job.id)
    return queue.enqueue(
        run_scan_job,
        str(submission.get("drive_url") or ""),
        str(submission.get("company_name") or "Company"),
        str(submission.get("lang") or "es"),
        str(submission.get("context_notes") or ""),
        contact,
        str(submission.get("full_name") or ""),
        str(submission.get("email") or ""),
        str(submission.get("phone") or ""),
        str(submission.get("source_mode") or "drive"),
        job_id=job.id,
        job_timeout=job_timeout,
        result_ttl=86400,
        meta=preserved_meta,
    )


def _drive_guard_before_scan(drive_url: str, source_mode: str) -> None:
    if source_mode == "upload" or not (drive_url or "").strip():
        return
    from scanner.crawl import extract_folder_id
    from scanner.drive_access_guard import DriveAccessCheckError, assert_drive_not_publicly_shared

    folder_id = extract_folder_id(drive_url)
    if not folder_id:
        return
    try:
        assert_drive_not_publicly_shared(folder_id)
    except DriveAccessCheckError as exc:
        raise ValueError(exc.bilingual_message()) from exc
    except FileNotFoundError:
        from scanner import config
        from scanner.drive_access_guard import credentials_unavailable_error

        if config.is_production():
            raise ValueError(credentials_unavailable_error().bilingual_message()) from None
        logger.warning("Drive credentials missing — skipping pre-scan permission check")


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

    _ensure_submission_meta(
        job,
        job_id=job_id,
        company_name=company_name,
        full_name=full_name,
        email=email,
        phone=phone,
        contact=combined_contact,
        drive_url=drive_url,
        lang=lang,
        context_notes=context_notes,
        source_mode=source_mode,
    )

    from app.submission_gates import (
        assert_recorded_privacy_or_raise,
        mark_worker_nda_hold,
        worker_hold_for_nda,
    )

    if job and worker_hold_for_nda(job):
        return mark_worker_nda_hold(job)

    if job:
        assert_recorded_privacy_or_raise(job)

    _drive_guard_before_scan(drive_url, source_mode)

    if is_agent_mode() and source_mode != "upload":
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
            if result.html_path:
                job.meta["report_html_path"] = result.html_path
            if share_note:
                job.meta["share_status_note"] = share_note
            from app.report_release import mark_scan_awaiting_review

            mark_scan_awaiting_review(job)
            job.save_meta()
            from app.growth_desk import on_scan_complete
            from app.report_release import require_report_release

            on_scan_complete(
                job,
                recommendation=result.recommendation,
                pending_review=require_report_release(),
            )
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


def sweep_growth_desk_retry_jobs() -> int:
    """RQ-scheduler/cron entrypoint — retry failed Monday/Slack sync."""
    from app.growth_desk import sweep_growth_desk_retries

    return sweep_growth_desk_retries()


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
    job.meta[META_AGENT_DISPATCHED_AT] = time.time()
    merge_submission_on_job(
        job,
        {
            "upload_folder_id": upload_folder_id,
            "uploaded_files": uploaded_payload,
            "upload_file_names": [f["name"] for f in uploaded_payload] if uploaded_payload else [],
        },
    )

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