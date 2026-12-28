"""Grant Drive reader on the report to the founder when CTH releases it."""

from __future__ import annotations

import logging

from rq.job import Job

from app.agent import get_agent_result
from scanner import config
from scanner.report_share import share_report_resource

logger = logging.getLogger(__name__)


def _founder_email_from_job(job: Job) -> str | None:
    submission = (job.meta or {}).get("submission") or {}
    email = str(submission.get("email") or "").strip()
    if email and "@" in email:
        return email
    contact = str(submission.get("contact") or "").strip()
    if contact and "@" in contact:
        return contact
    return None


def _report_url_from_job(job: Job) -> str | None:
    meta = job.meta or {}
    url = meta.get("report_url")
    if isinstance(url, str) and url.strip():
        return url.strip()
    agent_payload = get_agent_result(job)
    if isinstance(agent_payload, dict):
        for key in ("drive_folder_url", "report_url"):
            val = agent_payload.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    if job.is_finished and isinstance(job.result, dict):
        for key in ("drive_folder_url", "report_url"):
            val = job.result.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def share_report_with_founder_on_release(job: Job) -> None:
    if not config.DATAROOM_SHARE_WITH_FOUNDER:
        return
    report_url = _report_url_from_job(job)
    founder_email = _founder_email_from_job(job)
    if not report_url or not founder_email:
        return
    outcome = share_report_resource(
        report_url,
        founder_email=founder_email,
        share_operator=False,
    )
    if outcome.warnings:
        logger.warning(
            "founder_share on release job=%s warnings=%s", job.id, outcome.warnings
        )