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
    "pending_review": "started",
    "awaiting_nda": "queued",
    "failed": "failed",
}

STATUS_LABEL: dict[str, str] = {
    "queued": "Queued",
    "started": "Generating report",
    "finished": "Report ready",
    "pending_review": "Under CTH review",
    "awaiting_nda": "Awaiting signed NDA",
    "failed": "Could not complete",
}

STATUS_LABEL_ES: dict[str, str] = {
    "queued": "En cola",
    "started": "Generando informe",
    "finished": "Informe listo",
    "pending_review": "En revisión CTH",
    "awaiting_nda": "Pendiente de NDA firmado",
    "failed": "No se pudo completar",
}

_RESULT_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "company": "Company",
        "score": "Score",
        "notes": "Notes",
        "contact": "Contact",
        "email": "Email",
        "phone": "Phone",
        "source_upload": "Source: uploaded files",
        "source_drive": "Source: Google Drive",
        "default_company": "Company",
        "error_generic": "The scan could not be completed. Please contact CTH.",
    },
    "es": {
        "company": "Empresa",
        "score": "Puntuación",
        "notes": "Notas",
        "contact": "Contacto",
        "email": "Correo",
        "phone": "Teléfono",
        "source_upload": "Origen: archivos subidos",
        "source_drive": "Origen: Google Drive",
        "default_company": "Empresa",
        "error_generic": "No se pudo completar el escaneo. Contacta a CTH.",
    },
}


def _labels(ui_lang: str) -> dict[str, str]:
    return _RESULT_LABELS.get(ui_lang if ui_lang in _RESULT_LABELS else "es", _RESULT_LABELS["es"])


def friendly_status_label(status_key: str, *, ui_lang: str = "en") -> str:
    labels = STATUS_LABEL_ES if ui_lang == "es" else STATUS_LABEL
    return labels.get(status_key, status_key.replace("_", " ").title())


def public_otp_verify_error(*, ui_lang: str = "es") -> str:
    """Founder-facing OTP failure copy — no account or role hints."""
    if ui_lang == "en":
        return "Invalid or expired code. Check your email and try again."
    return "Código no válido o caducado. Comprueba el correo e inténtalo de nuevo."


def sanitize_user_error(message: str | None, *, ui_lang: str = "es") -> str:
    generic = _labels(ui_lang)["error_generic"]
    text = (message or "").strip()
    if not text:
        return generic
    if _INTERNAL_ERROR_RE.search(text):
        return generic
    if len(text) > 280:
        return text[:277] + "..."
    return text


def _public_result_lines(payload: dict[str, Any], *, ui_lang: str = "es") -> list[str]:
    L = _labels(ui_lang)
    company = payload.get("company_name") or payload.get("company") or L["default_company"]
    score = payload.get("overall_score")
    rec = payload.get("recommendation")
    lines: list[str] = []
    if company:
        lines.append(f"{L['company']}: {company}")
    if score is not None:
        lines.append(f"{L['score']}: {score}/5.0 — {rec or '—'}")
    warnings = payload.get("errors") or []
    safe_warnings = [
        str(w)
        for w in warnings
        if w and not _INTERNAL_ERROR_RE.search(str(w))
    ]
    if safe_warnings:
        lines.append(f"{L['notes']}: {'; '.join(safe_warnings)}")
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


def _submission_contact_lines(job: Job, *, ui_lang: str = "es") -> list[str]:
    L = _labels(ui_lang)
    submission = (job.meta or {}).get("submission") or {}
    lines: list[str] = []
    name = submission.get("full_name")
    email = submission.get("email")
    phone = submission.get("phone")
    if name:
        lines.append(f"{L['contact']}: {name}")
    if email:
        lines.append(f"{L['email']}: {mask_email_for_display(str(email))}")
    if phone:
        lines.append(f"{L['phone']}: {mask_phone_for_display(str(phone))}")
    source = submission.get("source_mode")
    if source == "upload":
        lines.append(L["source_upload"])
    elif source:
        lines.append(L["source_drive"])
    return lines


def build_status_context(
    job: Job,
    *,
    job_id: str,
    status_key: str,
    result_text: str | None,
    error_text: str | None,
    rq_result: Any = None,
    ui_lang: str = "es",
    access_granted: bool = False,
    report_auth_required: bool = False,
    auth_panel: str | None = None,
) -> dict[str, Any]:
    """Template context for the status panel."""
    from app.report_access import choose_report_link

    from flask import has_request_context

    from app.report_auth import ROLE_CTH, form_csrf_token, session_role_for_job
    from app.report_release import is_report_released, require_report_release
    report_link = choose_report_link(
        job,
        job_id=job_id,
        rq_result=rq_result,
        access_granted=access_granted,
    )
    role = session_role_for_job(job_id) if has_request_context() else None
    show_release_form = (
        status_key == "pending_review"
        and require_report_release()
        and not is_report_released(job)
        and role == ROLE_CTH
    )
    release_csrf_token = (
        form_csrf_token(job_id=job_id, action="release")
        if show_release_form
        else None
    )
    show_nda_confirm_form = (
        status_key == "awaiting_nda"
        and role == ROLE_CTH
    )
    nda_confirm_csrf_token = (
        form_csrf_token(job_id=job_id, action="confirm_nda")
        if show_nda_confirm_form
        else None
    )
    result_lines: list[str] = []
    if access_granted:
        result_lines.extend(_submission_contact_lines(job, ui_lang=ui_lang))
        agent_payload = get_agent_result(job)
        if isinstance(agent_payload, dict):
            result_lines.extend(_public_result_lines(agent_payload, ui_lang=ui_lang))
        elif isinstance(rq_result, dict) and status_key in (
            "finished",
            "pending_review",
        ):
            result_lines.extend(_public_result_lines(rq_result, ui_lang=ui_lang))
        elif result_text:
            result_lines.extend(filter_summary_text(result_text))

    return {
        "status": status_key,
        "status_label": friendly_status_label(status_key, ui_lang=ui_lang),
        "status_css": STATUS_CSS.get(status_key, status_key),
        "report_link": report_link,
        "result_lines": result_lines,
        "share_note": share_note_from_job(job) if access_granted else None,
        "error": sanitize_user_error(error_text, ui_lang=ui_lang) if error_text else None,
        "report_auth_required": report_auth_required,
        "auth_panel": auth_panel,
        "access_granted": access_granted,
        "show_release_form": show_release_form,
        "release_csrf_token": release_csrf_token,
        "show_nda_confirm_form": show_nda_confirm_form,
        "nda_confirm_csrf_token": nda_confirm_csrf_token,
    }


def agent_status_key(job: Job, fallback: str) -> str:
    """Map agent meta + RQ state to queued/started/finished/failed."""
    from app.report_release import is_report_released, require_report_release
    from app.submission_gates import scan_hold_status_key

    hold = scan_hold_status_key(job)
    if hold:
        return hold

    meta = job.meta or {}
    state = meta.get(META_AGENT_STATE)
    if state == AGENT_STATE_AWAITING and not meta.get("callback_processed"):
        return "started"
    if state == AGENT_STATE_COMPLETED or meta.get(META_AGENT_RESULT):
        if require_report_release() and not is_report_released(job):
            return "pending_review"
        return "finished"
    if fallback == "finished" and require_report_release() and not is_report_released(job):
        return "pending_review"
    if state == AGENT_STATE_FAILED or (
        meta.get("callback_processed") and meta.get("error")
    ):
        return "failed"
    if fallback:
        return fallback
    return "queued"