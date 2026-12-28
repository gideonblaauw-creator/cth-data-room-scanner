"""Privacy consent helpers (Ley 1581)."""

from __future__ import annotations

import scanner.config as cfg
from app.privacy_consent import (
    build_privacy_fields,
    consent_required,
    has_recorded_authorization,
    validate_privacy_authorization,
)


def test_consent_not_required_when_growth_desk_disabled(monkeypatch):
    monkeypatch.setattr(cfg, "DATAROOM_GROWTH_DESK_ENABLED", False)
    monkeypatch.setattr(cfg, "privacy_authorization_required", lambda: False)
    assert not consent_required()
    assert validate_privacy_authorization({}, ui_lang="en") is None


def test_consent_required_when_enabled(monkeypatch):
    monkeypatch.setattr(cfg, "DATAROOM_GROWTH_DESK_ENABLED", True)
    monkeypatch.setattr(cfg, "privacy_authorization_required", lambda: True)
    assert consent_required()
    err = validate_privacy_authorization({}, ui_lang="en")
    assert err and "privacy" in err.lower()


def test_build_privacy_fields_stores_version_and_marketing(monkeypatch):
    monkeypatch.setattr(cfg, "DATAROOM_PRIVACY_NOTICE_VERSION", "2026-12-28")
    fields = build_privacy_fields(
        {"privacy_consent": "1", "marketing_consent": "on"},
    )
    assert fields["privacy_notice_version"] == "2026-12-28"
    assert fields["marketing_consent"] is True
    assert fields["privacy_authorization_at"]


def test_has_recorded_authorization():
    assert not has_recorded_authorization({})
    assert has_recorded_authorization({"privacy_authorization_at": "2026-12-28T00:00:00+00:00"})