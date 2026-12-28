"""NDA hold and API privacy validation."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

import scanner.config as cfg
from app.submission_gates import (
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