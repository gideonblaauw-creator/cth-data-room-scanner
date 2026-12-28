"""
scanner/report_share.py
Grant reader access to generated reports (founder + optional CTH operator email).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from email.utils import parseaddr

from scanner import config
from scanner.drive_client import DriveClient
from scanner.drive_ids import extract_drive_resource_id

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class ReportShareResult:
    founder_shared: bool = False
    operator_shared: bool = False
    warnings: list[str] = field(default_factory=list)

    def status_note(self, *, lang: str = "es") -> str | None:
        """Non-sensitive note for the status page when sharing did not fully apply."""
        if not self.warnings:
            return None
        if lang == "en":
            return (
                "We could not confirm Drive sharing for your contact email. "
                "If the report link does not open, reply to CTH and we will fix access."
            )
        return (
            "No pudimos confirmar el acceso en Drive para tu email de contacto. "
            "Si el enlace no abre, responde a CTH y lo solucionamos."
        )


def is_valid_share_email(value: str) -> bool:
    addr = (value or "").strip()
    if not addr:
        return False
    _name, email = parseaddr(addr)
    if email and "@" in email:
        addr = email
    return bool(_EMAIL_RE.match(addr))


def normalize_share_email(value: str) -> str:
    _name, email = parseaddr(value.strip())
    return (email or value.strip()).lower()


def share_report_resource(
    report_url: str,
    *,
    founder_email: str | None = None,
    drive: DriveClient | None = None,
    share_founder: bool | None = None,
    share_operator: bool = True,
) -> ReportShareResult:
    """
    Share the Drive file/folder behind report_url with the founder (reader) and
    DATAROOM_SHARE_WITH_EMAIL when configured. Never raises — logs failures.
    """
    outcome = ReportShareResult()
    resource_id = extract_drive_resource_id(report_url)
    if not resource_id:
        outcome.warnings.append("could_not_parse_report_url")
        logger.warning("report_share: no Drive ID in url=%s", report_url[:120])
        return outcome

    include_founder = (
        config.DATAROOM_SHARE_WITH_FOUNDER
        if share_founder is None
        else share_founder
    )
    if not include_founder and not (share_operator and config.DATAROOM_SHARE_WITH_EMAIL):
        return outcome

    try:
        client = drive or DriveClient()
    except Exception as exc:
        outcome.warnings.append("drive_client_unavailable")
        logger.warning("report_share: Drive client unavailable: %s", exc)
        return outcome

    targets: list[tuple[str, str]] = []
    if include_founder and founder_email:
        if is_valid_share_email(founder_email):
            targets.append(("founder", normalize_share_email(founder_email)))
        else:
            outcome.warnings.append("invalid_founder_email")
            logger.info(
                "report_share: skipping founder share — not a valid email: %r",
                founder_email[:80],
            )

    operator = (config.DATAROOM_SHARE_WITH_EMAIL or "").strip()
    if share_operator and operator and is_valid_share_email(operator):
        norm_op = normalize_share_email(operator)
        if not any(email == norm_op for _role, email in targets):
            targets.append(("operator", norm_op))

    for role, email in targets:
        try:
            created = client.ensure_reader_permission(resource_id, email)
            if role == "founder":
                outcome.founder_shared = True
            else:
                outcome.operator_shared = True
            if not created:
                logger.debug(
                    "report_share: reader already granted for %s on %s",
                    email,
                    resource_id,
                )
        except Exception as exc:
            outcome.warnings.append(f"share_failed:{role}")
            logger.warning(
                "report_share: could not share %s with %s: %s",
                resource_id,
                email,
                exc,
            )

    return outcome