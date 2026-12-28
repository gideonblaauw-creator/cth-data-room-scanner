"""Ley 1581 privacy authorization capture for Growth desk integrations."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from scanner import config

_TRUTHY = frozenset({"on", "1", "true", "yes"})


def consent_required() -> bool:
    return config.privacy_authorization_required()


def parse_checkbox(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUTHY


def authorization_error(ui_lang: str = "es") -> str:
    if ui_lang == "en":
        return (
            "You must accept the privacy notice before submitting. "
            "Colombian law (Ley 1581) requires prior, informed authorization."
        )
    return (
        "Debes aceptar el aviso de privacidad antes de enviar. "
        "La Ley 1581 de Colombia exige autorización previa e informada."
    )


def build_privacy_fields(
    form: Mapping[str, str],
    *,
    authorized_at: datetime | None = None,
) -> dict[str, Any]:
    """Return submission fields to merge when privacy consent is checked."""
    when = authorized_at or datetime.now(timezone.utc)
    privacy = parse_checkbox(form.get("privacy_consent"))
    marketing = parse_checkbox(form.get("marketing_consent"))
    if not privacy:
        return {}
    return {
        "privacy_authorization_at": when.isoformat(),
        "privacy_notice_version": config.DATAROOM_PRIVACY_NOTICE_VERSION,
        "marketing_consent": marketing,
    }


def validate_privacy_authorization(form: Mapping[str, str], *, ui_lang: str) -> str | None:
    if not consent_required():
        return None
    if not parse_checkbox(form.get("privacy_consent")):
        return authorization_error(ui_lang)
    return None


def has_recorded_authorization(submission: Mapping[str, Any] | None) -> bool:
    if not submission:
        return False
    return bool((submission.get("privacy_authorization_at") or "").strip())


def consent_basis_label(submission: Mapping[str, Any]) -> str:
    version = (submission.get("privacy_notice_version") or "").strip() or "unknown"
    marketing = submission.get("marketing_consent")
    mkt = "marketing opt-in" if marketing else "no marketing opt-in"
    return f"Ley 1581 — notice {version} — {mkt}"