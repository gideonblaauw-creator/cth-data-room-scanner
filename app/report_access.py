"""
app/report_access.py
Serve generated HTML reports after email verification and CTH release approval.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rq.job import Job

from app.agent import META_AGENT_RESULT, get_agent_result
from scanner import config


def _html_path_from_payload(payload: dict[str, Any] | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    path = payload.get("html_path")
    if isinstance(path, str) and path.strip():
        return path.strip()
    return None


def report_html_path_from_job(job: Job, rq_result: Any = None) -> str | None:
    meta = job.meta or {}
    stored = meta.get("report_html_path")
    if isinstance(stored, str) and stored.strip():
        return stored.strip()

    agent_payload = get_agent_result(job)
    from_agent = _html_path_from_payload(agent_payload)
    if from_agent:
        return from_agent

    if isinstance(rq_result, dict):
        return _html_path_from_payload(rq_result)
    return None


def resolve_safe_report_path(path_str: str) -> Path | None:
    """Ensure the HTML report lives under OUTPUT_DIR before serving."""
    try:
        resolved = Path(path_str).resolve()
        root = config.OUTPUT_DIR.resolve()
        resolved.relative_to(root)
    except (ValueError, OSError):
        return None
    if not resolved.is_file():
        return None
    return resolved


def inline_report_href(job_id: str) -> str:
    prefix = config.APPLICATION_ROOT.rstrip("/")
    return f"{prefix}/status/{job_id}/report"


def external_report_url(job: Job, rq_result: Any = None) -> str | None:
    meta = job.meta or {}
    url = meta.get("report_url")
    if isinstance(url, str) and url.strip():
        return url.strip()

    agent_payload = get_agent_result(job)
    if isinstance(agent_payload, dict):
        drive = agent_payload.get("drive_folder_url")
        if isinstance(drive, str) and drive.strip():
            return drive.strip()

    if isinstance(rq_result, dict):
        drive = rq_result.get("drive_folder_url") or rq_result.get("report_url")
        if isinstance(drive, str) and drive.strip():
            return drive.strip()
    return None


def choose_report_link(
    job: Job,
    *,
    job_id: str,
    rq_result: Any = None,
    access_granted: bool = True,
) -> str | None:
    """Prefer access-controlled inline HTML over external Drive/Docs links."""
    if not access_granted:
        return None
    from app.report_release import is_report_released

    if not is_report_released(job):
        return None
    html_path = report_html_path_from_job(job, rq_result)
    if config.DATAROOM_SERVE_REPORT_INLINE and html_path:
        safe = resolve_safe_report_path(html_path)
        if safe is not None:
            return inline_report_href(job_id)
    external = external_report_url(job, rq_result)
    if external and access_granted:
        return external
    return None