"""Form field validation for scan submissions."""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(
    r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
    re.IGNORECASE,
)
_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")


def validate_full_name(value: str) -> str | None:
    text = (value or "").strip()
    if len(text) < 2:
        return "Indica tu nombre completo. / Enter your full name."
    if len(text) > 200:
        return "Nombre demasiado largo. / Full name is too long."
    return None


def validate_email(value: str) -> str | None:
    text = (value or "").strip()
    if not text:
        return "Indica un email válido. / Enter a valid email address."
    if len(text) > 254 or not _EMAIL_RE.match(text):
        return "Email no válido. / Invalid email address."
    return None


def normalize_phone_e164(value: str) -> str:
    """Strip spaces, dashes, and parentheses; keep leading +."""
    return re.sub(r"[\s().-]", "", (value or "").strip())


def validate_phone(value: str) -> str | None:
    text = (value or "").strip()
    if not text:
        return "Indica un teléfono válido. / Enter a valid phone number."
    normalized = normalize_phone_e164(text)
    if not normalized.startswith("+"):
        return (
            "Teléfono no válido (formato E.164, ej. +57 300 000 0000). "
            "/ Invalid phone (E.164 format, e.g. +57 300 000 0000)."
        )
    if not _E164_RE.match(normalized):
        return (
            "Teléfono no válido (formato E.164, ej. +57 300 000 0000). "
            "/ Invalid phone (E.164 format, e.g. +57 300 000 0000)."
        )
    return None


def legacy_contact_display(
    *,
    full_name: str = "",
    email: str = "",
    phone: str = "",
    contact: str = "",
) -> str:
    """Backward-compatible single contact string for webhooks and email."""
    if full_name or email or phone:
        parts = [p for p in (full_name, email, phone) if p]
        return " — ".join(parts)
    return (contact or "").strip()