"""Form field validation for scan submissions."""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(
    r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
    re.IGNORECASE,
)
# International phone: optional +, digits, spaces, dashes, parens; 8–20 digit chars
_PHONE_DIGITS_RE = re.compile(r"^\+?[\d\s().-]{8,24}$")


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


def validate_phone(value: str) -> str | None:
    text = (value or "").strip()
    if not text:
        return "Indica un teléfono válido. / Enter a valid phone number."
    if not _PHONE_DIGITS_RE.match(text):
        return (
            "Teléfono no válido (usa formato internacional, ej. +57 300 000 0000). "
            "/ Invalid phone (use international format, e.g. +57 300 000 0000)."
        )
    digits = re.sub(r"\D", "", text)
    if len(digits) < 8 or len(digits) > 15:
        return "Teléfono debe tener entre 8 y 15 dígitos. / Phone must have 8–15 digits."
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