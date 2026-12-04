"""Drive report sharing — founder + operator, idempotency and failures."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from scanner import config
from scanner.report_share import (
    ReportShareResult,
    is_valid_share_email,
    share_report_resource,
)


@pytest.fixture
def share_env(monkeypatch, tmp_path):
    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))
    monkeypatch.setattr(config, "DATAROOM_SHARE_WITH_FOUNDER", True)
    monkeypatch.setattr(config, "DATAROOM_SHARE_WITH_EMAIL", "ops@cth.test")


class TestEmailValidation:
    def test_valid_emails(self):
        assert is_valid_share_email("founder@test.com")
        assert is_valid_share_email("Founder Name <founder@test.com>")

    def test_invalid_contact_name_only(self):
        assert not is_valid_share_email("Maria Lopez")


class TestShareReportResource:
    def test_grants_founder_and_operator(self, share_env):
        drive = MagicMock()
        drive.ensure_reader_permission.side_effect = [True, True]

        result = share_report_resource(
            "https://docs.google.com/document/d/abc123Doc/edit",
            founder_email="founder@test.com",
            drive=drive,
        )

        assert result.founder_shared is True
        assert result.operator_shared is True
        assert not result.warnings
        assert drive.ensure_reader_permission.call_count == 2
        drive.ensure_reader_permission.assert_any_call("abc123Doc", "founder@test.com")
        drive.ensure_reader_permission.assert_any_call("abc123Doc", "ops@cth.test")

    def test_idempotent_when_already_shared(self, share_env):
        drive = MagicMock()
        drive.ensure_reader_permission.return_value = False

        share_report_resource(
            "https://drive.google.com/file/d/file99/view",
            founder_email="founder@test.com",
            drive=drive,
        )
        assert drive.ensure_reader_permission.call_count == 2

    def test_invalid_founder_still_shares_operator(self, share_env):
        drive = MagicMock()
        drive.ensure_reader_permission.return_value = True

        result = share_report_resource(
            "https://drive.google.com/drive/folders/folder55",
            founder_email="Not An Email",
            drive=drive,
        )

        assert result.founder_shared is False
        assert result.operator_shared is True
        assert "invalid_founder_email" in result.warnings
        drive.ensure_reader_permission.assert_called_once_with("folder55", "ops@cth.test")

    def test_drive_failure_keeps_warnings(self, share_env):
        drive = MagicMock()
        drive.ensure_reader_permission.side_effect = RuntimeError("api down")

        result = share_report_resource(
            "https://drive.google.com/drive/folders/x1",
            founder_email="founder@test.com",
            drive=drive,
        )

        assert not result.founder_shared
        assert "share_failed:founder" in result.warnings
        assert result.status_note() is not None

    def test_disabled_founder_env(self, share_env, monkeypatch):
        monkeypatch.setattr(config, "DATAROOM_SHARE_WITH_FOUNDER", False)
        drive = MagicMock()
        drive.ensure_reader_permission.return_value = True

        result = share_report_resource(
            "https://drive.google.com/drive/folders/x1",
            founder_email="founder@test.com",
            drive=drive,
        )

        assert not result.founder_shared
        drive.ensure_reader_permission.assert_called_once_with("x1", "ops@cth.test")