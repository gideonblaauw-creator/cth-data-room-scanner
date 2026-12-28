"""RQ job.meta['submission'] shape — shared by web enqueue and worker."""

from __future__ import annotations

from typing import Any

from redis import Redis
from rq.job import Job


def build_submission_record(
    *,
    company_name: str,
    full_name: str,
    email: str,
    phone: str,
    contact: str,
    drive_url: str,
    lang: str,
    context_notes: str,
    source_mode: str,
    upload_file_names: list[str] | None = None,
    uploaded_files: list[dict[str, Any]] | None = None,
    upload_folder_id: str | None = None,
    privacy_authorization_at: str | None = None,
    privacy_notice_version: str | None = None,
    marketing_consent: bool | None = None,
) -> dict[str, Any]:
    names = list(upload_file_names or [])
    record: dict[str, Any] = {
        "company_name": company_name,
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "contact": contact,
        "drive_url": drive_url,
        "lang": lang,
        "context_notes": context_notes,
        "source_mode": source_mode,
        "upload_file_names": names,
    }
    if upload_folder_id:
        record["upload_folder_id"] = upload_folder_id
    if uploaded_files is not None:
        record["uploaded_files"] = uploaded_files
    if privacy_authorization_at:
        record["privacy_authorization_at"] = privacy_authorization_at
    if privacy_notice_version:
        record["privacy_notice_version"] = privacy_notice_version
    if marketing_consent is not None:
        record["marketing_consent"] = bool(marketing_consent)
    return record


def persist_submission_on_job(job: Job, submission: dict[str, Any]) -> None:
    job.meta = job.meta or {}
    job.meta["submission"] = submission
    job.save_meta()


def persist_submission_by_id(redis_conn: Redis, job_id: str, submission: dict[str, Any]) -> None:
    job = Job.fetch(job_id, connection=redis_conn)
    persist_submission_on_job(job, submission)


def merge_submission_on_job(job: Job, updates: dict[str, Any]) -> dict[str, Any]:
    job.meta = job.meta or {}
    current = dict(job.meta.get("submission") or {})
    current.update(updates)
    job.meta["submission"] = current
    job.save_meta()
    return current