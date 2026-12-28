"""NDA hold and API privacy validation."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

import scanner.config as cfg
from app.submission_gates import (
    assert_recorded_privacy_or_raise,
    confirm_nda_for_job,
    validate_api_submission_payload,
    worker_hold_for_nda,
)


def test_api_privacy_required_in_production(monkeypatch):
    monkeypatch.setattr(cfg, "privacy_authorization_required", lambda: True)
    monkeypatch.setattr(cfg, "privacy_notice_configured", lambda: True)
    assert validate_api_submission_payload({}) is not None
    assert validate_api_submission_payload({"privacy_consent": "1"}) is None


def test_worker_nda_hold_until_confirmed(monkeypatch):
    monkeypatch.setattr(cfg, "nda_gate_enabled", lambda: True)
    job = MagicMock()
    job.meta = {"submission": {"company_name": "Co"}}
    assert worker_hold_for_nda(job) is True
    job.meta["submission"]["nda_confirmed_at"] = "2026-12-28T00:00:00+00:00"
    assert worker_hold_for_nda(job) is False


def test_confirm_nda_records_reviewer():
    job = MagicMock()
    job.meta = {"submission": {"company_name": "Co"}}
    payload = confirm_nda_for_job(job, reviewer="reviewer@cth.test")
    assert payload["nda_confirmed_by"] == "reviewer@cth.test"
    assert job.meta["submission"]["nda_confirmed_at"]


def test_assert_privacy_requires_durable_redis_record(monkeypatch):
    monkeypatch.setattr(cfg, "privacy_authorization_required", lambda: True)
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://fakeredis/0")
    job = MagicMock()
    job.id = "meta-only-job"
    job.meta = {
        "submission": {"privacy_authorization_at": "2026-12-28T12:00:00+00:00"}
    }
    with patch("app.privacy_authorization_store.load_authorization_record", return_value=None):
        with pytest.raises(ValueError, match="durable authorization record"):
            assert_recorded_privacy_or_raise(job)


def test_future_submission_api_must_persist_before_enqueue(monkeypatch):
    """
    Guard note for future JSON/programmatic submission endpoints (none wired today).

    validate_api_submission_payload only validates inbound consent fields. Workers fail
    closed unless persist_authorization_record ran before enqueue (same ordering as
    app.main.submit_scan). Passing API validation alone is not enough.
    """
    monkeypatch.setattr(cfg, "privacy_authorization_required", lambda: True)
    monkeypatch.setattr(cfg, "privacy_notice_configured", lambda: True)
    assert validate_api_submission_payload({"privacy_consent": "1"}) is None

    monkeypatch.setattr(cfg, "REDIS_URL", "redis://fakeredis/0")
    job = MagicMock()
    job.id = "api-shaped-manual-job"
    job.meta = {}
    with patch("app.privacy_authorization_store.load_authorization_record", return_value=None):
        with pytest.raises(ValueError, match="durable authorization record"):
            assert_recorded_privacy_or_raise(job)