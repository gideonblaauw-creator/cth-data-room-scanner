"""Privacy-safe Slack alerts for Growth desk (no PII)."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from scanner import config

logger = logging.getLogger(__name__)


class SlackWebhookError(RuntimeError):
    pass


def submission_reference(job_id: str) -> str:
    """Opaque short ref — not the full UUID in Slack if avoidable; use prefix."""
    jid = (job_id or "").strip()
    if len(jid) <= 12:
        return f"DS-{jid}"
    return f"DS-{jid[:8]}"


def post_growth_slack_message(*, text: str) -> None:
    url = config.DATAROOM_GROWTH_SLACK_WEBHOOK_URL
    if not url:
        raise SlackWebhookError("Slack webhook not configured")
    body = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status >= 400:
                raise SlackWebhookError(f"Slack HTTP {resp.status}")
    except urllib.error.URLError as exc:
        raise SlackWebhookError(str(exc)) from exc


def alert_intake(job_id: str) -> None:
    ref = submission_reference(job_id)
    post_growth_slack_message(
        text=(
            f"[{config.GROWTH_DESK_SOURCE_APP}] New submission — ref {ref} — status: intake"
        ),
    )


def alert_scan_complete(job_id: str, *, pending_review: bool) -> None:
    ref = submission_reference(job_id)
    status = "scan_complete_pending_review" if pending_review else "scan_complete"
    post_growth_slack_message(
        text=f"[{config.GROWTH_DESK_SOURCE_APP}] Submission {ref} — status: {status}",
    )


def alert_review_released(job_id: str) -> None:
    ref = submission_reference(job_id)
    post_growth_slack_message(
        text=f"[{config.GROWTH_DESK_SOURCE_APP}] Submission {ref} — status: review_released",
    )