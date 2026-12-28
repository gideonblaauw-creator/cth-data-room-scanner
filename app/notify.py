"""
app/notify.py
Plain SMTP notifications for new submissions and scan job outcomes.
If SMTP is not configured, logs a warning and returns without raising.
"""

from __future__ import annotations

import logging
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from scanner import config

logger = logging.getLogger(__name__)


def _smtp_configured() -> bool:
    return bool(config.SMTP_HOST)


def _smtp_auth_configured() -> bool:
    return bool(config.SMTP_USER and config.SMTP_PASSWORD)


def _warn_not_configured(context: str) -> None:
    logger.warning(
        "SMTP notification skipped (%s): set SMTP_HOST (NOTIFY_EMAIL=%s)",
        context,
        config.NOTIFY_EMAIL,
    )


def _smtp_from_address() -> str:
    if config.SMTP_FROM:
        return config.SMTP_FROM
    if config.SMTP_USER:
        return config.SMTP_USER
    return "CTH Scanner <noreply@cleantechhub.net>"


def _send_message(msg: EmailMessage, *, context: str) -> bool:
    if not _smtp_configured():
        _warn_not_configured(context)
        return False
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as smtp:
            if config.SMTP_STARTTLS:
                smtp.starttls()
            if _smtp_auth_configured():
                smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
            smtp.send_message(msg)
        logger.info("Notification sent: %s → %s", context, msg["To"])
        return True
    except Exception:
        logger.exception("Failed to send notification: %s", context)
        return False


def send_mail(subject: str, body: str) -> bool:
    """Send plain-text email to NOTIFY_EMAIL. Never raises on misconfiguration."""
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = _smtp_from_address()
    msg["To"] = config.NOTIFY_EMAIL
    msg.set_content(body)
    return _send_message(msg, context=subject)


def send_mail_to_address(*, to_address: str, subject: str, body: str) -> bool:
    """Send plain-text email to a specific recipient (e.g. report access OTP)."""
    recipient = (to_address or "").strip()
    if not recipient:
        logger.warning("send_mail_to_address skipped: empty recipient (%s)", subject)
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = _smtp_from_address()
    msg["To"] = recipient
    msg.set_content(body)
    return _send_message(msg, context=subject)


def notify_report_access_code(*, to_email: str, job_id: str, code: str) -> bool:
    minutes = max(1, config.DATAROOM_OTP_TTL_SECONDS // 60)
    body = "\n".join(
        [
            "Your CleantechHUB data room report access code",
            "",
            f"Code: {code}",
            f"Job ID: {job_id}",
            f"This code expires in {minutes} minutes.",
            "",
            "If you did not request this code, you can ignore this email.",
        ]
    )
    return send_mail_to_address(
        to_address=to_email,
        subject="[CTH Scanner] Report access code",
        body=body,
    )


def notify_submission(
    *,
    company_name: str,
    contact: str,
    drive_url: str,
    job_id: str,
    submitted_at: datetime | None = None,
    full_name: str = "",
    email: str = "",
    phone: str = "",
    source_mode: str = "drive",
) -> bool:
    when = (submitted_at or datetime.now(timezone.utc)).isoformat()
    body = "\n".join(
        [
            "New CTH data room scan submission",
            "",
            f"Company:    {company_name}",
            f"Full name:  {full_name or '(not provided)'}",
            f"Email:      {email or '(not provided)'}",
            f"Phone:      {phone or '(not provided)'}",
            f"Contact:    {contact or '(not provided)'}",
            f"Source:     {source_mode}",
            f"Drive:      {drive_url or '(upload only)'}",
            f"Time:       {when}",
            f"Job ID:     {job_id}",
        ]
    )
    return send_mail(f"[CTH Scanner] New submission — {company_name}", body)


def notify_job_finished(
    *,
    company_name: str,
    job_id: str,
    overall_score: float | None,
    recommendation: str | None,
    drive_folder_url: str | None,
    summary: str | None,
) -> bool:
    body = "\n".join(
        [
            "CTH data room scan completed",
            "",
            f"Company:        {company_name}",
            f"Job ID:         {job_id}",
            f"Score:          {overall_score if overall_score is not None else 'n/a'}",
            f"Recommendation: {recommendation or 'n/a'}",
            f"Drive report:   {drive_folder_url or '(not uploaded)'}",
            "",
            "Summary:",
            summary or "",
        ]
    )
    return send_mail(f"[CTH Scanner] Scan complete — {company_name}", body)


def notify_job_failed(
    *,
    company_name: str,
    job_id: str,
    drive_url: str,
    error_line: str,
) -> bool:
    body = "\n".join(
        [
            "CTH data room scan failed",
            "",
            f"Company:  {company_name}",
            f"Job ID:   {job_id}",
            f"Drive:    {drive_url}",
            f"Error:    {error_line}",
        ]
    )
    return send_mail(f"[CTH Scanner] Scan failed — {company_name}", body)


def format_worker_error(exc: BaseException) -> str:
    return str(exc).strip() or exc.__class__.__name__