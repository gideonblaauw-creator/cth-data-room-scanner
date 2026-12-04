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
from datetime import date, datetime, timezone
from typing import Any, Callable

from rq.job import Job

from scanner import config
from scanner.crawl import extract_folder_id
from scanner.render import render_report, save_html, slugify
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


def _webhook_payload(
    *,
    submission_id: str,
    company: str,
    contact: str,
    drive_url: str,
    lang: str,
    context_notes: str,
) -> dict[str, Any]:
    return {
        "submission_id": submission_id,
        "company": company,
        "contact": contact,
        "drive_url": drive_url,
        "callback_url": build_callback_url(submission_id),
        "lang": lang,
        "context_notes": context_notes,
    }


def dispatch_agent_scan(
    *,
    submission_id: str,
    company: str,
    contact: str,
    drive_url: str,
    lang: str,
    context_notes: str,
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
    body: dict[str, Any], submission_id: str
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
    raw = (job.meta or {}).get("agent_dispatched_at")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def is_agent_job_timed_out(job: Job, *, now: float | None = None) -> bool:
    if not (job.meta or {}).get("agent_pending"):
        return False
    if (job.meta or {}).get("callback_processed"):
        return False
    dispatched = agent_dispatched_at(job)
    if dispatched is None:
        return False
    now = now if now is not None else time.time()
    return (now - dispatched) >= agent_timeout_seconds()


def mark_agent_job_failed(job: Job, reason: str) -> None:
    job.meta = job.meta or {}
    if job.meta.get("callback_processed"):
        return
    job.meta["agent_pending"] = False
    job.meta["error"] = sanitize_agent_error(reason)
    job.meta["callback_processed"] = True
    job.save_meta()
    if _JobStatus is not None:
        try:
            job.set_status(_JobStatus.FAILED)
        except Exception:
            logger.exception("Could not set RQ job status to failed for %s", job.id)


def fail_agent_job_timeout(job: Job) -> str:
    reason = (
        f"No agent callback received within {config.DATAROOM_AGENT_TIMEOUT_MINUTES} minutes."
    )
    mark_agent_job_failed(job, reason)
    return reason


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
) -> dict[str, Any]:
    company_name = scoring.get("company", {}).get("name", "Company")
    html_path, pdf_path = _render_from_scoring(scoring, lang=lang)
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
    job.meta["agent_pending"] = False
    job.meta["callback_processed"] = True
    job.meta["report_url"] = report_url
    job.save_meta()
    job.result = payload
    if _JobStatus is not None:
        try:
            job.set_status(_JobStatus.FINISHED)
        except Exception:
            logger.exception("Could not set RQ job status to finished for %s", job.id)
    return payload


def process_agent_callback(
    job: Job,
    body: dict[str, Any],
    *,
    submission_id: str,
    lang: str,
    company_name: str,
    drive_url: str,
    notify_complete: Callable[..., Any],
    notify_failed: Callable[..., Any],
) -> tuple[int, dict[str, str]]:
    """Returns (http_status, json_body). Idempotent for processed jobs."""
    job.meta = job.meta or {}
    if job.meta.get("callback_processed"):
        return 200, {"status": "ok", "message": "already processed"}

    if is_agent_job_timed_out(job):
        fail_agent_job_timeout(job)
        return 200, {"status": "ok", "message": "already timed out"}

    kind, result, report_url, error = validate_callback_body(body, submission_id)

    if kind == "failed":
        mark_agent_job_failed(job, error or "Agent reported failure")
        notify_failed(
            company_name=company_name,
            job_id=submission_id,
            drive_url=drive_url,
            error_line=job.meta.get("error", "Agent reported failure"),
        )
        return 200, {"status": "ok"}

    folder_id = extract_folder_id(drive_url)
    scan_date = (result or {}).get("company", {}).get("scan_date")
    scan_date = scan_date or date.today().isoformat()
    scoring = _normalize_scoring(
        result,  # type: ignore[arg-type]
        company_name,
        lang,
        scan_date,
        folder_id,
    )
    payload = finalize_agent_success(
        job,
        scoring=scoring,
        report_url=report_url or "",
        lang=lang,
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


def wait_for_agent_callback(job: Job) -> dict[str, Any]:
    """Poll job meta until callback or timeout (agent worker path)."""
    deadline = time.time() + agent_timeout_seconds()
    while time.time() < deadline:
        job.refresh()
        if job.meta.get("callback_processed"):
            if job.meta.get("error"):
                raise RuntimeError(job.meta["error"])
            if job.result:
                return job.result
            break
        time.sleep(1.5)

    job.refresh()
    if is_agent_job_timed_out(job):
        fail_agent_job_timeout(job)
        raise RuntimeError(job.meta.get("error", "Agent callback timeout"))

    raise RuntimeError("Agent callback did not produce a result")