"""Tests for SMTP notification helpers."""

from __future__ import annotations

import socket
from unittest.mock import MagicMock, patch

import pytest

from app import notify
from scanner import config


@pytest.fixture(autouse=True)
def smtp_env(monkeypatch):
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(config, "SMTP_PORT", 587)
    monkeypatch.setattr(config, "SMTP_USER", "scanner@cleantechhub.net")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "secret")
    monkeypatch.setattr(config, "SMTP_FROM", "CTH Scanner <scanner@cleantechhub.net>")
    monkeypatch.setattr(config, "SMTP_STARTTLS", True)
    monkeypatch.setattr(config, "NOTIFY_EMAIL", "gideon.blaauw@cleantechhub.net")


class TestSendMail:
    def test_skips_when_smtp_not_configured(self, monkeypatch, caplog):
        monkeypatch.setattr(config, "SMTP_HOST", "")
        with caplog.at_level("WARNING"):
            ok = notify.send_mail("Subject", "Body")
        assert ok is False
        assert any("SMTP notification skipped" in r.message for r in caplog.records)

    def test_sends_via_smtp(self):
        mock_smtp = MagicMock()
        mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
        mock_smtp.__exit__ = MagicMock(return_value=False)

        with patch("app.notify.smtplib.SMTP", return_value=mock_smtp) as smtp_cls:
            ok = notify.notify_submission(
                company_name="Acme",
                contact="founder@acme.com",
                drive_url="https://drive.google.com/drive/folders/abc123456789",
                job_id="job-1",
            )

        assert ok is True
        smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=30)
        mock_smtp.starttls.assert_called_once()
        mock_smtp.login.assert_called_once_with(
            "scanner@cleantechhub.net", "secret"
        )
        mock_smtp.send_message.assert_called_once()
        msg = mock_smtp.send_message.call_args[0][0]
        assert msg["To"] == "gideon.blaauw@cleantechhub.net"
        assert "Acme" in msg.get_content()

    def test_send_failure_logs_no_raise(self, caplog):
        with patch("app.notify.smtplib.SMTP", side_effect=OSError("network down")):
            with caplog.at_level("ERROR"):
                ok = notify.send_mail("Fail", "Body")
        assert ok is False
        assert any("Failed to send notification" in r.message for r in caplog.records)


class TestOptionalSmtpAuth:
    def test_no_login_without_credentials(self, monkeypatch):
        monkeypatch.setattr(config, "SMTP_USER", "")
        monkeypatch.setattr(config, "SMTP_PASSWORD", "")
        mock_smtp = MagicMock()
        mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
        mock_smtp.__exit__ = MagicMock(return_value=False)

        with patch("app.notify.smtplib.SMTP", return_value=mock_smtp):
            ok = notify.send_mail("No auth", "Body")

        assert ok is True
        mock_smtp.login.assert_not_called()
        mock_smtp.send_message.assert_called_once()


class TestLiveSmtpRelay:
    def test_submission_and_completion_emails_no_auth(self, monkeypatch):
        pytest.importorskip("aiosmtpd")
        from aiosmtpd.controller import Controller

        recorded: list = []

        class RecordingHandler:
            async def handle_DATA(self, server, session, envelope):
                recorded.append(envelope)
                return "250 OK"

        handler = RecordingHandler()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        controller = Controller(handler, hostname="127.0.0.1", port=port)
        controller.start()
        try:
            monkeypatch.setattr(config, "SMTP_HOST", "127.0.0.1")
            monkeypatch.setattr(config, "SMTP_PORT", port)
            monkeypatch.setattr(config, "SMTP_USER", "")
            monkeypatch.setattr(config, "SMTP_PASSWORD", "")
            monkeypatch.setattr(config, "SMTP_STARTTLS", False)
            monkeypatch.setattr(
                config, "NOTIFY_EMAIL", "gideon.blaauw@cleantechhub.net"
            )

            assert notify.notify_submission(
                company_name="RelayCo",
                contact="founder@relay.com",
                drive_url="https://drive.google.com/drive/folders/abcdefghij",
                job_id="live-job-1",
            )
            assert notify.notify_job_finished(
                company_name="RelayCo",
                job_id="live-job-1",
                overall_score=4.0,
                recommendation="go",
                drive_folder_url="https://drive.google.com/drive/folders/out123",
                summary="Scan complete",
            )

            assert len(recorded) == 2
            for envelope in recorded:
                assert "gideon.blaauw@cleantechhub.net" in envelope.rcpt_tos
            subjects = [
                line.decode()
                for env in recorded
                for line in env.content.split(b"\n")
                if line.lower().startswith(b"subject:")
            ]
            assert any("New submission" in s for s in subjects)
            assert any("Scan complete" in s for s in subjects)
        finally:
            controller.stop()


class TestJobNotifications:
    def test_notify_job_finished(self):
        mock_smtp = MagicMock()
        mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
        mock_smtp.__exit__ = MagicMock(return_value=False)

        with patch("app.notify.smtplib.SMTP", return_value=mock_smtp):
            ok = notify.notify_job_finished(
                company_name="Acme",
                job_id="j-2",
                overall_score=3.5,
                recommendation="Proceed with caution",
                drive_folder_url="https://drive.google.com/drive/folders/out",
                summary="Scan complete",
            )
        assert ok is True
        body = mock_smtp.send_message.call_args[0][0].get_content()
        assert "3.5" in body
        assert "Proceed with caution" in body

    def test_notify_job_failed(self):
        mock_smtp = MagicMock()
        mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
        mock_smtp.__exit__ = MagicMock(return_value=False)

        with patch("app.notify.smtplib.SMTP", return_value=mock_smtp):
            ok = notify.notify_job_failed(
                company_name="Acme",
                job_id="j-3",
                drive_url="https://drive.google.com/x",
                error_line="Drive folder not found",
            )
        assert ok is True
        assert "Drive folder not found" in mock_smtp.send_message.call_args[0][0].get_content()