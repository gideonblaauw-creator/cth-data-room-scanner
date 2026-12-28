"""
Enqueue-safe Growth desk sync: Monday items + privacy-safe Slack.
Never raises to callers; retries via Redis sorted set.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from redis import Redis
from rq.job import Job

from app.growth_desk import monday as monday_client
from app.growth_desk import slack as slack_client
from app.growth_desk.verdicts import (
    VERDICT_PENDING,
    recommendation_to_fit_go,
    recommendation_to_verdict,
)
from app.notify import send_mail_to_address
from app.privacy_consent import consent_basis_label, has_recorded_authorization
from scanner import config

logger = logging.getLogger(__name__)

META_GROWTH_DESK = "growth_desk"
PHASE_INTAKE = "intake"
PHASE_SCAN_COMPLETE = "scan_complete"
PHASE_REVIEW_RELEASED = "review_released"

_RETRY_DELAYS = (60, 300, 900, 3600, 7200)


def _redis_conn() -> Redis:
    return Redis.from_url(config.REDIS_URL)


def _restricted_ops_link(job_id: str) -> str:
    return f"{config.ops_base_url().rstrip('/')}/status/{job_id}"


def _growth_meta(job: Job) -> dict[str, Any]:
    meta = (job.meta or {}).get(META_GROWTH_DESK)
    if not isinstance(meta, dict):
        return {}
    return dict(meta)


def _save_growth_meta(job: Job, growth: dict[str, Any]) -> None:
    job.meta = job.meta or {}
    job.meta[META_GROWTH_DESK] = growth
    job.save_meta()


def _submission(job: Job) -> dict[str, Any]:
    raw = (job.meta or {}).get("submission") or {}
    return dict(raw) if isinstance(raw, dict) else {}


def _item_display_name(submission: dict[str, Any], job_id: str) -> str:
    company = (submission.get("company_name") or "").strip()
    if company:
        return company
    full_name = (submission.get("full_name") or "").strip()
    if full_name:
        return full_name
    return f"Submission {job_id[:8]}"


def _notify_failure_once(job: Job, growth: dict[str, Any], *, phase: str, detail: str) -> None:
    if growth.get("failure_email_sent"):
        return
    recipient = config.GROWTH_DESK_FAILURE_NOTIFY_EMAIL
    if not recipient:
        return
    body = "\n".join(
        [
            "Growth desk sync failure (Data Room Scanner)",
            "",
            f"Phase: {phase}",
            f"Submission ID: {job.id}",
            f"Detail: {detail}",
            "",
            "Intake was not blocked; retries are queued.",
        ]
    )
    if send_mail_to_address(
        to_address=recipient,
        subject=f"[CTH Scanner] Growth desk sync failed — {job.id[:8]}",
        body=body,
    ):
        growth["failure_email_sent"] = True


def _schedule_retry(job_id: str, phase: str, attempt: int) -> None:
    if attempt >= config.GROWTH_DESK_MAX_RETRY_ATTEMPTS:
        logger.warning(
            "Growth desk retries exhausted for job=%s phase=%s", job_id, phase
        )
        return
    delay = _RETRY_DELAYS[min(attempt, len(_RETRY_DELAYS) - 1)]
    payload = json.dumps({"job_id": job_id, "phase": phase, "attempt": attempt + 1})
    score = time.time() + delay
    try:
        _redis_conn().zadd(config.GROWTH_DESK_RETRY_QUEUE_KEY, {payload: score})
    except Exception:
        logger.exception("Failed to queue growth desk retry job=%s", job_id)


def _mark_phase(growth: dict[str, Any], phase: str, status: str) -> None:
    phases = growth.setdefault("phases", {})
    if not isinstance(phases, dict):
        phases = {}
        growth["phases"] = phases
    phases[phase] = status


def _run_intake(job: Job, submission: dict[str, Any], growth: dict[str, Any]) -> None:
    job_id = job.id
    item_name = _item_display_name(submission, job_id)
    company = (submission.get("company_name") or item_name).strip()
    email = (submission.get("email") or "").strip()
    consent = consent_basis_label(submission)
    link = _restricted_ops_link(job_id)

    item_id = growth.get("monday_item_id")
    if config.growth_desk_monday_configured():
        if item_id:
            monday_client.update_submission_item(
                item_id=str(item_id),
                company_name=company,
                email=email,
                verdict=VERDICT_PENDING,
                fit_go="",
                consent_basis=consent,
                restricted_link=link,
                submission_id=job_id,
            )
        else:
            new_id = monday_client.create_submission_item(
                item_name=item_name,
                company_name=company,
                email=email,
                verdict=VERDICT_PENDING,
                fit_go="",
                consent_basis=consent,
                restricted_link=link,
                submission_id=job_id,
            )
            growth["monday_item_id"] = new_id

    if config.growth_desk_slack_configured() and not growth.get("intake_slack_sent"):
        slack_client.alert_intake(job_id)
        growth["intake_slack_sent"] = True

    _mark_phase(growth, PHASE_INTAKE, "ok")


def _run_scan_complete(
    job: Job,
    submission: dict[str, Any],
    growth: dict[str, Any],
    *,
    recommendation: str | None,
    pending_review: bool,
) -> None:
    job_id = job.id
    verdict = recommendation_to_verdict(recommendation)
    item_id = growth.get("monday_item_id")

    if config.growth_desk_monday_configured():
        if not item_id:
            _run_intake(job, submission, growth)
            item_id = growth.get("monday_item_id")
        if item_id:
            monday_client.update_submission_item(
                item_id=str(item_id),
                verdict=verdict,
            )

    if config.growth_desk_slack_configured() and not growth.get("scan_slack_sent"):
        slack_client.alert_scan_complete(job_id, pending_review=pending_review)
        growth["scan_slack_sent"] = True

    _mark_phase(growth, PHASE_SCAN_COMPLETE, "ok")


def _run_review_released(
    job: Job,
    submission: dict[str, Any],
    growth: dict[str, Any],
    *,
    recommendation: str | None,
) -> None:
    job_id = job.id
    fit_go = recommendation_to_fit_go(recommendation)
    verdict = recommendation_to_verdict(recommendation)
    item_id = growth.get("monday_item_id")

    if config.growth_desk_monday_configured():
        if not item_id:
            _run_intake(job, submission, growth)
            item_id = growth.get("monday_item_id")
        if item_id:
            monday_client.update_submission_item(
                item_id=str(item_id),
                verdict=verdict,
                fit_go=fit_go,
            )

    if config.growth_desk_slack_configured() and not growth.get("release_slack_sent"):
        slack_client.alert_review_released(job_id)
        growth["release_slack_sent"] = True

    _mark_phase(growth, PHASE_REVIEW_RELEASED, "ok")


def _execute_phase(job: Job, phase: str, **kwargs: Any) -> None:
    if not config.growth_desk_enabled():
        return
    submission = _submission(job)
    if not has_recorded_authorization(submission):
        logger.info(
            "Growth desk skip job=%s phase=%s (no recorded authorization)", job.id, phase
        )
        return

    growth = _growth_meta(job)
    phases = growth.get("phases") or {}
    if isinstance(phases, dict) and phases.get(phase) == "ok":
        return

    try:
        if phase == PHASE_INTAKE:
            _run_intake(job, submission, growth)
        elif phase == PHASE_SCAN_COMPLETE:
            _run_scan_complete(job, submission, growth, **kwargs)
        elif phase == PHASE_REVIEW_RELEASED:
            _run_review_released(job, submission, growth, **kwargs)
        else:
            raise ValueError(f"unknown phase {phase}")
        _save_growth_meta(job, growth)
    except Exception as exc:
        logger.exception("Growth desk sync failed job=%s phase=%s", job.id, phase)
        attempt = int(kwargs.get("attempt") or growth.get("retry_attempt") or 0)
        _notify_failure_once(job, growth, phase=phase, detail=str(exc))
        growth["last_error"] = str(exc)
        growth["retry_attempt"] = attempt
        _save_growth_meta(job, growth)
        _schedule_retry(job.id, phase, attempt)


def on_submission_enqueued(job: Job) -> None:
    try:
        _execute_phase(job, PHASE_INTAKE)
    except Exception:
        logger.exception("Growth desk on_submission_enqueued unexpected error")


def on_scan_complete(
    job: Job,
    *,
    recommendation: str | None,
    pending_review: bool,
) -> None:
    try:
        _execute_phase(
            job,
            PHASE_SCAN_COMPLETE,
            recommendation=recommendation,
            pending_review=pending_review,
        )
    except Exception:
        logger.exception("Growth desk on_scan_complete unexpected error")


def on_review_released(job: Job, *, recommendation: str | None) -> None:
    try:
        _execute_phase(
            job,
            PHASE_REVIEW_RELEASED,
            recommendation=recommendation,
        )
    except Exception:
        logger.exception("Growth desk on_review_released unexpected error")


def recommendation_from_job(job: Job) -> str | None:
    if job.is_finished and job.result and isinstance(job.result, dict):
        rec = job.result.get("recommendation")
        if rec:
            return str(rec)
    agent_result = (job.meta or {}).get("agent_result")
    if isinstance(agent_result, dict) and agent_result.get("recommendation"):
        return str(agent_result["recommendation"])
    return None


def sweep_growth_desk_retries() -> int:
    """Process due retry entries; suitable for cron/RQ scheduler."""
    if not config.growth_desk_enabled():
        return 0
    redis_conn = _redis_conn()
    now = time.time()
    processed = 0
    try:
        due = redis_conn.zrangebyscore(
            config.GROWTH_DESK_RETRY_QUEUE_KEY, 0, now, start=0, num=20
        )
    except Exception:
        logger.exception("Growth desk retry sweep: redis read failed")
        return 0

    for raw in due:
        redis_conn.zrem(config.GROWTH_DESK_RETRY_QUEUE_KEY, raw)
        try:
            item = json.loads(raw)
            job_id = item["job_id"]
            phase = item["phase"]
            attempt = int(item.get("attempt", 1))
        except (json.JSONDecodeError, KeyError, TypeError):
            continue
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            logger.warning("Growth desk retry: job not found %s", job_id)
            continue
        extra: dict[str, Any] = {"attempt": attempt}
        if phase == PHASE_SCAN_COMPLETE:
            from app.report_release import require_report_release

            pending = require_report_release()
            extra["recommendation"] = recommendation_from_job(job)
            extra["pending_review"] = pending
        elif phase == PHASE_REVIEW_RELEASED:
            extra["recommendation"] = recommendation_from_job(job)
        _execute_phase(job, phase, **extra)
        processed += 1
    return processed