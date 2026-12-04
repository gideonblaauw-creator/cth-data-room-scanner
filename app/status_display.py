"""
app/status_display.py
Founder-facing labels and sanitization for the job status page.
"""

from __future__ import annotations

import re
from typing import Any

from rq.job import Job

from app.agent import (
    AGENT_STATE_AWAITING,
    AGENT_STATE_COMPLETED,
    AGENT_STATE_FAILED,
    META_AGENT_RESULT,
    META_AGENT_STATE,
    get_agent_result,
)

_PATH_LINE_RE = re.compile(
    r"^(\s*(HTML|PDF|Drive)\s*:|.*/(?:output|app|tmp|var|secrets)/)",
    re.IGNORECASE,
)
_INTERNAL_ERROR_RE = re.compile(
    r"(traceback|file \"|site-packages|/app/|/output/|GOOGLE_APPLICATION)",
    re.IGNORECASE,
)

STATUS_CSS: dict[str, str] = {
    "queued": "queued",
    "started": "started",
    "finished": "finished",
    "failed": "failed",
}

STATUS_LABEL: dict[str, str] = {
    "queued": "Queued",
    "started": "Generating report",
    "finished": "Report ready",
    "failed": "Could not complete",
}

STATUS_LABEL_ES: dict[str, str] = {
    "queued": "En cola",
    "started": "Generando informe",
    "finished": "Informe listo",
    "failed": "No se pudo completar",
}


def friendly_status_label(status_key: str, *, ui_lang: str = "en") -> str:
    labels = STATUS_LABEL_ES if ui_lang == "es" else STATUS_LABEL
    return labels.get(status_key, status_key.replace("_", " ").title())


def sanitize_user_error(message: str | None) -> str:
    text = (message or "").strip()
    if not text:
        return "The scan could not be completed. Please contact CTH."
    if _INTERNAL_ERROR_RE.search(text):
        return "The scan could not be completed. Please contact CTH."
    if len(text) > 280:
        return text[:277] + "..."
    return text


def _public_result_lines(payload: dict[str, Any]) -> list[str]:
    company = payload.get("company_name") or payload.get("company") or "Company"
    score = payload.get("overall_score")
    rec = payload.get("recommendation")
    lines: list[str] = []
    if company:
        lines.append(f"Company: {company}")
    if score is not None:
        lines.append(f"Score: {score}/5.0 — {rec or '—'}")
    warnings = payload.get("errors") or []
    safe_warnings = [
        str(w)
        for w in warnings
        if w and not _INTERNAL_ERROR_RE.search(str(w))
    ]
    if safe_warnings:
        lines.append(f"Notes: {'; '.join(safe_warnings)}")
    return lines


def filter_summary_text(summary: str | None) -> list[str]:
    """Drop filesystem paths from legacy summary blobs."""
    if not summary:
        return []
    lines: list[str] = []
    for raw in summary.splitlines():
        line = raw.strip()
        if not line:
            continue
        if _PATH_LINE_RE.search(line):
            continue
        if line.startswith("✅"):
            line = line.lstrip("✅ ").strip()
        if _INTERNAL_ERROR_RE.search(line):
            continue
        lines.append(line)
    return lines


def report_url_from_job(job: Job, rq_result: Any = None) -> str | None:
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
        drive = rq_result.get("drive_folder_url")
        if isinstance(drive, str) and drive.strip():
            return drive.strip()
    return None


def share_note_from_job(job: Job) -> str | None:
    meta = job.meta or {}
    note = meta.get("share_status_note")
    if isinstance(note, str) and note.strip():
        return note.strip()
    return None


def mask_email_for_display(email: str) -> str:
    text = (email or "").strip()
    if not text or "@" not in text:
        return "***"
    local, _, domain = text.partition("@")
    if len(local) <= 1:
        masked_local = "*"
    else:
        masked_local = f"{local[0]}***"
    return f"{masked_local}@{domain}"


def mask_phone_for_display(phone: str) -> str:
    normalized = re.sub(r"[\s().-]", "", (phone or "").strip())
    if not normalized.startswith("+"):
        digits = re.sub(r"\D", "", normalized)
        if len(digits) < 4:
            return "+***"
        return f"+*** *** {digits[-4:]}"
    digits = normalized[1:]
    if len(digits) < 4:
        return "+***"
    country = digits[:2]
    return f"+{country} *** *** {digits[-4:]}"


def _submission_contact_lines(job: Job) -> list[str]:
    submission = (job.meta or {}).get("submission") or {}
    lines: list[str] = []
    name = submission.get("full_name")
    email = submission.get("email")
    phone = submission.get("phone")
    if name:
        lines.append(f"Contact: {name}")
    if email:
        lines.append(f"Email: {mask_email_for_display(str(email))}")
    if phone:
        lines.append(f"Phone: {mask_phone_for_display(str(phone))}")
    source = submission.get("source_mode")
    if source == "upload":
        lines.append("Source: uploaded files")
    elif source:
        lines.append("Source: Google Drive")
    return lines


def build_status_context(
    job: Job,
    *,
    status_key: str,
    result_text: str | None,
    error_text: str | None,
    rq_result: Any = None,
    ui_lang: str = "es",
) -> dict[str, Any]:
    """Template context for the status panel."""
    report_link = report_url_from_job(job, rq_result)
    result_lines: list[str] = _submission_contact_lines(job)

    agent_payload = get_agent_result(job)
    if isinstance(agent_payload, dict):
        result_lines.extend(_public_result_lines(agent_payload))
    elif isinstance(rq_result, dict) and status_key == "finished":
        result_lines.extend(_public_result_lines(rq_result))
    elif result_text:
        result_lines.extend(filter_summary_text(result_text))

    return {
        "status": status_key,
        "status_label": friendly_status_label(status_key, ui_lang=ui_lang),
        "status_css": STATUS_CSS.get(status_key, status_key),
        "report_link": report_link,
        "result_lines": result_lines,
        "share_note": share_note_from_job(job),
        "error": sanitize_user_error(error_text) if error_text else None,
    }


def agent_status_key(job: Job, fallback: str) -> str:
    """Map agent meta + RQ state to queued/started/finished/failed."""
    meta = job.meta or {}
    state = meta.get(META_AGENT_STATE)
    if state == AGENT_STATE_AWAITING and not meta.get("callback_processed"):
        return "started"
    if state == AGENT_STATE_COMPLETED or meta.get(META_AGENT_RESULT):
        return "finished"
    if state == AGENT_STATE_FAILED or (
        meta.get("callback_processed") and meta.get("error")
    ):
        return "failed"
    if fallback:
        return fallback
    return "queued"