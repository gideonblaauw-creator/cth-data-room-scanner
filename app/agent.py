"""
app/agent.py
External Grok/Cursor agent webhook dispatch, callback validation, and job finalization.
"""

from __future__ import annotations

import hmac
import json
import logging
import time
import urllib.error
import urllib.request
from datetime import date
from typing import Any, Callable

from rq.job import Job

from scanner import config
from scanner.crawl import extract_folder_id
from scanner.render import render_report, save_html, slugify
from scanner.report_share import share_report_resource
from scanner.score_runner import _normalize_scoring

logger = logging.getLogger(__name__)

PILLAR_IDS = (
    "bm",
    "team",
    "traction",
    "financials",
    "impact",
    "legal",
    "market",
    "investor_readiness",
)

AGENT_STATE_AWAITING = "awaiting_agent"
AGENT_STATE_COMPLETED = "completed"
AGENT_STATE_FAILED = "failed"

META_AGENT_STATE = "agent_state"
META_AGENT_RESULT = "agent_result"
META_AGENT_DISPATCHED_AT = "agent_dispatched_at"

try:
    from rq.job import JobStatus as _JobStatus
except ImportError:  # pragma: no cover
    _JobStatus = None  # type: ignore[misc, assignment]


def is_agent_mode() -> bool:
    return config.DATAROOM_AI_MODE == "agent"


def agent_env_configured() -> bool:
    return bool(
        config.DATAROOM_AGENT_WEBHOOK_URL
        and config.DATAROOM_AGENT_WEBHOOK_SECRET
        and config.DATAROOM_CALLBACK_TOKEN
    )


def build_callback_url(submission_id: str) -> str:
    root = config.DATAROOM_PUBLIC_BASE_URL.rstrip("/")
    prefix = config.APPLICATION_ROOT.rstrip("/")
    return f"{root}{prefix}/api/internal/result/{submission_id}"


def sanitize_agent_error(message: str) -> str:
    text = (message or "").strip()
    if len(text) > 280:
        return text[:277] + "..."
    return text or "Agent request failed"


def _pending_key() -> str:
    return config.AGENT_PENDING_JOBS_KEY


def register_awaiting_job(job_id: str, redis_conn) -> None:
    redis_conn.sadd(_pending_key(), job_id)


def unregister_awaiting_job(job_id: str, redis_conn) -> None:
    redis_conn.srem(_pending_key(), job_id)


def _webhook_payload(
    *,
    submission_id: str,
    company: str,
    contact: str,
    drive_url: str,
    lang: str,
    context_notes: str,
    full_name: str = "",
    email: str = "",
    phone: str = "",
    source: str = "drive",
    uploaded_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload = {
        "submission_id": submission_id,
        "company": company,
        "contact": contact,
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "drive_url": drive_url,
        "source": source,
        "uploaded_files": uploaded_files or [],
        "callback_url": build_callback_url(submission_id),
        "lang": lang,
        "context_notes": context_notes,
    }
    if source == "drive" and drive_url:
        payload["requirements"] = {
            "drive_access_check": {
                "description_en": (
                    "Before reading documents, confirm the folder and its files "
                    "are not shared with 'Anyone with the link' or domain-wide "
                    "access. Set callback field drive_access_verified to true "
                    "only after that check passes."
                ),
                "description_es": (
                    "Antes de leer documentos, confirma que la carpeta y sus "
                    "archivos no están compartidos como «cualquiera con el enlace» "
                    "ni con acceso amplio de dominio. Envía drive_access_verified "
                    "true en el callback solo si la verificación pasó."
                ),
                "callback_field": "drive_access_verified",
            }
        }
    return payload


def dispatch_agent_scan(
    *,
    submission_id: str,
    company: str,
    contact: str,
    drive_url: str,
    lang: str,
    context_notes: str,
    full_name: str = "",
    email: str = "",
    phone: str = "",
    source: str = "drive",
    uploaded_files: list[dict[str, Any]] | None = None,
    max_attempts: int = 3,
) -> None:
    """Build payload and POST to agent webhook with exponential backoff."""
    payload = _webhook_payload(
        submission_id=submission_id,
        company=company,
        contact=contact,
        drive_url=drive_url,
        lang=lang,
        context_notes=context_notes,
        full_name=full_name,
        email=email,
        phone=phone,
        source=source,
        uploaded_files=uploaded_files,
    )
    post_agent_webhook(payload, max_attempts=max_attempts)


def post_agent_webhook(payload: dict[str, Any], *, max_attempts: int = 3) -> None:
    """POST JSON to the agent webhook with exponential backoff."""
    if not config.DATAROOM_AGENT_WEBHOOK_URL:
        raise EnvironmentError("DATAROOM_AGENT_WEBHOOK_URL is not set")

    secret = config.DATAROOM_AGENT_WEBHOOK_SECRET
    if not secret:
        raise EnvironmentError("DATAROOM_AGENT_WEBHOOK_SECRET is not set")

    body = json.dumps(payload).encode("utf-8")
    last_error = "Unknown error"

    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(
            config.DATAROOM_AGENT_WEBHOOK_URL,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {secret}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                if 200 <= resp.status < 300:
                    logger.info(
                        "Agent webhook accepted submission_id=%s",
                        payload.get("submission_id"),
                    )
                    return
                last_error = f"Webhook returned HTTP {resp.status}"
        except urllib.error.HTTPError as exc:
            last_error = f"Webhook returned HTTP {exc.code}"
            logger.warning(
                "Agent webhook attempt %s/%s failed: %s",
                attempt,
                max_attempts,
                last_error,
            )
        except urllib.error.URLError as exc:
            last_error = str(exc.reason) if hasattr(exc, "reason") else str(exc)
            logger.warning(
                "Agent webhook attempt %s/%s failed: %s",
                attempt,
                max_attempts,
                last_error,
            )

        if attempt < max_attempts:
            time.sleep(2 ** (attempt - 1))

    raise RuntimeError(sanitize_agent_error(last_error))


def verify_callback_auth(auth_header: str | None) -> bool:
    token = config.DATAROOM_CALLBACK_TOKEN
    if not token or not auth_header:
        return False
    prefix = "Bearer "
    if not auth_header.startswith(prefix):
        return False
    supplied = auth_header[len(prefix) :].strip()
    return hmac.compare_digest(supplied, token)


def validate_callback_body(
    body: dict[str, Any],
    submission_id: str,
    *,
    require_drive_access_verified: bool = False,
) -> tuple[str, dict[str, Any] | None, str | None, str | None]:
    """
    Returns (kind, result_dict, report_url, error_message).
    kind is 'completed' or 'failed'; raises ValueError for invalid shape.
    """
    if not isinstance(body, dict):
        raise ValueError("Body must be a JSON object")

    if body.get("submission_id") != submission_id:
        raise ValueError("submission_id mismatch")

    status = body.get("status")
    if status not in ("completed", "failed"):
        raise ValueError("status must be 'completed' or 'failed'")

    if status == "failed":
        err = body.get("error")
        if err is not None and not isinstance(err, str):
            raise ValueError("error must be a string")
        return "failed", None, None, (err or "Agent reported failure")

    if require_drive_access_verified and body.get("drive_access_verified") is not True:
        raise ValueError(
            "drive_access_verified must be true when status is completed "
            "(Drive must not be public or domain-wide before results are accepted)"
        )

    result = body.get("result")
    if not isinstance(result, dict):
        raise ValueError("result must be an object when status is completed")

    report_url = body.get("report_url")
    if not report_url or not isinstance(report_url, str):
        raise ValueError("report_url is required when status is completed")

    if "company" not in result or not isinstance(result["company"], dict):
        raise ValueError("result.company is required")
    if "overall" not in result or not isinstance(result["overall"], dict):
        raise ValueError("result.overall is required")
    if "pillars" not in result or not isinstance(result["pillars"], dict):
        raise ValueError("result.pillars is required")

    for pid in PILLAR_IDS:
        if pid not in result["pillars"]:
            raise ValueError(f"result.pillars.{pid} is required")

    return "completed", result, report_url, None


def _render_from_scoring(
    scoring: dict[str, Any], *, lang: str
) -> tuple[str, str | None]:
    company_name = scoring.get("company", {}).get("name", "Company")
    slug = slugify(company_name)
    scan_date = scoring.get("company", {}).get("scan_date") or date.today().isoformat()
    html = render_report(scoring, lang=lang)
    html_path = save_html(html, slug, scan_date)
    pdf_path = html_path.replace(".html", ".pdf")
    pdf_ok = False
    try:
        from scanner.pdf import convert as pdf_convert

        pdf_ok = pdf_convert(html_path, pdf_path)
    except Exception:
        logger.exception("PDF generation failed during agent callback")
    return html_path, pdf_path if pdf_ok else None


def agent_timeout_seconds() -> float:
    return float(config.DATAROOM_AGENT_TIMEOUT_MINUTES) * 60.0


def agent_dispatched_at(job: Job) -> float | None:
    raw = (job.meta or {}).get(META_AGENT_DISPATCHED_AT)
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def is_awaiting_agent(job: Job) -> bool:
    meta = job.meta or {}
    return (
        meta.get(META_AGENT_STATE) == AGENT_STATE_AWAITING
        and not meta.get("callback_processed")
    )


def is_agent_job_timed_out(job: Job, *, now: float | None = None) -> bool:
    if not is_awaiting_agent(job):
        return False
    dispatched = agent_dispatched_at(job)
    if dispatched is None:
        return False
    now = now if now is not None else time.time()
    return (now - dispatched) >= agent_timeout_seconds()


def get_agent_result(job: Job) -> dict[str, Any] | None:
    meta = job.meta or {}
    stored = meta.get(META_AGENT_RESULT)
    return stored if isinstance(stored, dict) else None


def mark_agent_job_failed(
    job: Job, reason: str, redis_conn=None, *, job_id: str | None = None
) -> None:
    job.meta = job.meta or {}
    if job.meta.get("callback_processed"):
        return
    job.meta[META_AGENT_STATE] = AGENT_STATE_FAILED
    job.meta["error"] = sanitize_agent_error(reason)
    job.meta["callback_processed"] = True
    job.save_meta()
    jid = job_id or job.id
    if redis_conn is not None and jid:
        unregister_awaiting_job(jid, redis_conn)
    if _JobStatus is not None:
        try:
            job.set_status(_JobStatus.FAILED)
        except Exception:
            logger.exception("Could not set RQ job status to failed for %s", job.id)


def fail_agent_job_timeout(job: Job, redis_conn=None) -> str:
    reason = (
        f"No agent callback received within {config.DATAROOM_AGENT_TIMEOUT_MINUTES} minutes."
    )
    mark_agent_job_failed(job, reason, redis_conn)
    return reason


def apply_agent_timeout_for_job(job: Job, redis_conn) -> bool:
    """Mark a single overdue awaiting job failed. Returns True if timed out."""
    if is_agent_job_timed_out(job):
        fail_agent_job_timeout(job, redis_conn)
        return True
    return False


def sweep_agent_timeouts(redis_conn) -> int:
    """Fail all overdue awaiting-agent jobs. Returns count marked failed."""
    key = _pending_key()
    members = redis_conn.smembers(key) or []
    failed = 0
    for raw_id in members:
        job_id = raw_id.decode() if isinstance(raw_id, bytes) else str(raw_id)
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            unregister_awaiting_job(job_id, redis_conn)
            continue
        if apply_agent_timeout_for_job(job, redis_conn):
            failed += 1
    return failed


def _build_summary(
    company: str,
    score: float,
    recommendation: str,
    html_path: str,
    pdf_path: str | None,
    drive_url: str,
) -> str:
    lines = [
        f"✅ Scan complete: {company}",
        f"   Score: {score}/5.0 — {recommendation}",
        f"   HTML:  {html_path}",
        f"   PDF:   {pdf_path or '(not generated)'}",
        f"   Drive: {drive_url}",
    ]
    return "\n".join(lines)


def finalize_agent_success(
    job: Job,
    *,
    scoring: dict[str, Any],
    report_url: str,
    lang: str,
    founder_email: str | None = None,
    redis_conn=None,
) -> dict[str, Any]:
    company_name = scoring.get("company", {}).get("name", "Company")
    html_path, pdf_path = _render_from_scoring(scoring, lang=lang)
    share_outcome = share_report_resource(
        report_url,
        founder_email=founder_email,
        share_founder=False,
    )
    overall = scoring.get("overall", {})
    payload = {
        "summary": _build_summary(
            company_name,
            overall.get("score", 0.0),
            overall.get("recommendation", "unknown"),
            html_path,
            pdf_path,
            report_url,
        ),
        "company_name": company_name,
        "slug": slugify(company_name),
        "overall_score": overall.get("score", 0.0),
        "recommendation": overall.get("recommendation", "unknown"),
        "html_path": html_path,
        "pdf_path": pdf_path,
        "drive_folder_url": report_url,
        "errors": [],
    }
    job.meta = job.meta or {}
    job.meta[META_AGENT_STATE] = AGENT_STATE_COMPLETED
    job.meta["callback_processed"] = True
    job.meta["report_url"] = report_url
    job.meta["report_html_path"] = html_path
    share_note = share_outcome.status_note(lang=lang)
    if isinstance(share_note, str) and share_note.strip():
        job.meta["share_status_note"] = share_note.strip()
    job.meta[META_AGENT_RESULT] = payload
    from app.report_release import mark_scan_awaiting_review

    mark_scan_awaiting_review(job)
    job.save_meta()
    from app.growth_desk import on_scan_complete
    from app.report_release import require_report_release

    on_scan_complete(
        job,
        recommendation=str(payload.get("recommendation") or ""),
        pending_review=require_report_release(),
    )
    if redis_conn is not None:
        unregister_awaiting_job(job.id, redis_conn)
    return payload


def process_agent_callback(
    job: Job,
    body: dict[str, Any],
    *,
    submission_id: str,
    lang: str,
    company_name: str,
    drive_url: str,
    redis_conn,
    notify_complete: Callable[..., Any],
    notify_failed: Callable[..., Any],
) -> tuple[int, dict[str, str]]:
    """Returns (http_status, json_body). Idempotent for processed jobs."""
    job.meta = job.meta or {}
    if job.meta.get("callback_processed"):
        return 200, {"status": "ok", "message": "already processed"}

    if is_agent_job_timed_out(job):
        fail_agent_job_timeout(job, redis_conn)
        return 200, {"status": "ok", "message": "already timed out"}

    submission_meta = (job.meta or {}).get("submission") or {}
    drive_source = bool(
        str(submission_meta.get("drive_url") or drive_url or "").strip()
        and str(submission_meta.get("source_mode") or "drive") != "upload"
    )
    kind, result, report_url, error = validate_callback_body(
        body,
        submission_id,
        require_drive_access_verified=drive_source,
    )

    if kind == "failed":
        mark_agent_job_failed(job, error or "Agent reported failure", redis_conn)
        notify_failed(
            company_name=company_name,
            job_id=submission_id,
            drive_url=drive_url,
            error_line=job.meta.get("error", "Agent reported failure"),
        )
        return 200, {"status": "ok"}

    if drive_url:
        folder_id = extract_folder_id(drive_url)
    else:
        folder_id = str(
            submission_meta.get("upload_folder_id") or f"upload:{submission_id}"
        )
    scan_date = (result or {}).get("company", {}).get("scan_date")
    scan_date = scan_date or date.today().isoformat()
    scoring = _normalize_scoring(
        result,  # type: ignore[arg-type]
        company_name,
        lang,
        scan_date,
        folder_id,
    )
    founder_email = (
        str(submission_meta.get("email") or "").strip()
        or str(submission_meta.get("contact") or "").strip()
        or None
    )
    if founder_email and "@" not in founder_email:
        founder_email = None
    payload = finalize_agent_success(
        job,
        scoring=scoring,
        report_url=report_url or "",
        lang=lang,
        founder_email=founder_email,
        redis_conn=redis_conn,
    )
    notify_complete(
        company_name=company_name,
        job_id=submission_id,
        overall_score=payload.get("overall_score"),
        recommendation=payload.get("recommendation"),
        drive_folder_url=report_url,
        summary=payload.get("summary"),
    )
    return 200, {"status": "ok"}


def mark_job_awaiting_agent(job: Job, redis_conn) -> dict[str, str]:
    """After successful webhook dispatch — worker returns immediately."""
    job.meta = job.meta or {}
    job.meta[META_AGENT_STATE] = AGENT_STATE_AWAITING
    job.meta[META_AGENT_DISPATCHED_AT] = time.time()
    job.meta["callback_processed"] = False
    job.save_meta()
    register_awaiting_job(job.id, redis_conn)
    return {"agent_state": AGENT_STATE_AWAITING}


def agent_status_for_display(job: Job) -> str:
    """UI status label — awaiting jobs show as started, not RQ finished."""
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
    return ""


def agent_result_summary(job: Job) -> str | None:
    stored = get_agent_result(job)
    if stored:
        summary = stored.get("summary")
        return str(summary) if summary is not None else None
    return None


def agent_error_message(job: Job) -> str | None:
    meta = job.meta or {}
    if meta.get(META_AGENT_STATE) == AGENT_STATE_FAILED or (
        meta.get("callback_processed") and meta.get("error")
    ):
        return str(meta.get("error") or "Scan failed")
    return None