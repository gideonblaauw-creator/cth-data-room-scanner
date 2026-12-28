"""Confidential report access, release gate, and security headers."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.report_auth import (
    ROLE_CTH,
    ROLE_FOUNDER,
    grant_job_access,
    may_view_report,
    store_otp,
    verify_otp,
)
from app.report_release import (
    STATUS_RELEASED,
    mark_scan_awaiting_review,
    release_report_for_job,
)
from scanner import config


@pytest.fixture
def secured_report_env(monkeypatch, tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(config, "OUTPUT_DIR", out)
    monkeypatch.setattr(config, "APPLICATION_ROOT", "/dataroom")
    monkeypatch.setattr(config, "DATAROOM_SERVE_REPORT_INLINE", True)
    monkeypatch.setattr(config, "DATAROOM_REPORT_AUTH_DISABLED", False)
    monkeypatch.setattr(config, "DATAROOM_REPORT_ACCESS_SECRET", "test-session-secret")
    monkeypatch.setattr(config, "DATAROOM_REQUIRE_REPORT_RELEASE", True)
    monkeypatch.setattr(config, "DATAROOM_CTH_REVIEWER_TOKEN", "cth-reviewer-token")
    monkeypatch.setattr(
        config,
        "DATAROOM_CTH_REVIEWER_EMAILS",
        "reviewer@cleantechhub.net",
    )
    return out


def _finished_job(meta_extra=None):
    job = MagicMock()
    job.is_finished = True
    job.is_failed = False
    job.get_status.return_value = "finished"
    job.meta = {
        "submission": {"email": "founder@example.com", "company_name": "Co"},
        **(meta_extra or {}),
    }
    job.refresh = MagicMock()
    return job


class TestReportAccessGate:
    def test_unauthenticated_report_route_returns_401(
        self, secured_report_env, monkeypatch
    ):
        report = secured_report_env / "co-2026-01.html"
        report.write_text("<html><body>secret</body></html>", encoding="utf-8")

        job = _finished_job(
            {
                "report_html_path": str(report),
                "report_release_status": STATUS_RELEASED,
            }
        )

        monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
        with patch("app.main.Redis") as redis_cls, patch("app.main.Queue"):
            conn = MagicMock()
            conn.ping.return_value = True
            redis_cls.from_url.return_value = conn
            from app.main import create_app

            app = create_app()

        with patch("app.main.Job") as job_cls, patch(
            "app.main.sweep_agent_timeouts"
        ), patch("app.main.apply_agent_timeout_for_job"):
            job_cls.fetch.return_value = job
            res = app.test_client().get("/dataroom/status/job-1/report")

        assert res.status_code == 401

    def test_founder_session_without_release_cannot_view(
        self, secured_report_env, monkeypatch
    ):
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
        with patch("app.main.Redis") as redis_cls, patch("app.main.Queue"):
            conn = MagicMock()
            conn.ping.return_value = True
            redis_cls.from_url.return_value = conn
            from app.main import create_app

            app = create_app()
        job = _finished_job({"report_release_status": "pending"})
        mark_scan_awaiting_review(job)
        with app.test_request_context("/"):
            grant_job_access("job-1", role=ROLE_FOUNDER, email="founder@example.com")
            assert may_view_report(job, "job-1") is False

    def test_cth_reviewer_can_view_pending(self, secured_report_env, monkeypatch):
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
        with patch("app.main.Redis") as redis_cls, patch("app.main.Queue"):
            conn = MagicMock()
            conn.ping.return_value = True
            redis_cls.from_url.return_value = conn
            from app.main import create_app

            app = create_app()
        job = _finished_job({"report_release_status": "pending"})
        with app.test_request_context("/"):
            grant_job_access("job-1", role=ROLE_CTH, email="reviewer@cleantechhub.net")
            assert may_view_report(job, "job-1") is True

    def test_release_endpoint_requires_cth_auth(self, secured_report_env, monkeypatch):
        job = _finished_job({"report_release_status": "pending"})
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
        with patch("app.main.Redis") as redis_cls, patch("app.main.Queue"):
            conn = MagicMock()
            conn.ping.return_value = True
            redis_cls.from_url.return_value = conn
            from app.main import create_app

            app = create_app()

        with patch("app.main.Job") as job_cls:
            job_cls.fetch.return_value = job
            client = app.test_client()
            denied = client.post("/dataroom/api/internal/review/job-1/release")
            assert denied.status_code == 401
            ok = client.post(
                "/dataroom/api/internal/review/job-1/release",
                headers={"Authorization": "Bearer cth-reviewer-token"},
            )
        assert ok.status_code == 200
        assert job.meta["report_release_status"] == STATUS_RELEASED


class TestOtpFlow:
    def test_store_and_verify_otp(self):
        redis_conn = MagicMock()
        redis_conn.eval.return_value = 1
        assert store_otp(redis_conn, "job", "a@b.com", "123456") is True
        assert verify_otp(redis_conn, "job", "a@b.com", "123456") is True

    def test_verify_otp_fails_when_redis_unavailable(self):
        redis_conn = MagicMock()
        redis_conn.eval.side_effect = ConnectionError("down")
        assert verify_otp(redis_conn, "job", "a@b.com", "123456") is False

    def test_otp_invalidated_after_max_attempts(self, monkeypatch):
        from fakeredis import FakeRedis

        monkeypatch.setattr(config, "DATAROOM_OTP_MAX_VERIFY_ATTEMPTS", 3)
        redis_conn = FakeRedis()
        store_otp(redis_conn, "job-otp", "founder@example.com", "111111")
        for _ in range(3):
            assert verify_otp(redis_conn, "job-otp", "founder@example.com", "000000") is False
        assert verify_otp(redis_conn, "job-otp", "founder@example.com", "111111") is False

    def test_job_fail_window_survives_new_code(self, monkeypatch):
        from fakeredis import FakeRedis

        monkeypatch.setattr(config, "DATAROOM_OTP_MAX_VERIFY_ATTEMPTS", 10)
        monkeypatch.setattr(config, "DATAROOM_OTP_JOB_MAX_FAILED_ATTEMPTS", 2)
        redis_conn = FakeRedis()
        store_otp(redis_conn, "job-window", "founder@example.com", "222222")
        assert verify_otp(redis_conn, "job-window", "founder@example.com", "bad") is False
        store_otp(redis_conn, "job-window", "founder@example.com", "333333")
        assert verify_otp(redis_conn, "job-window", "founder@example.com", "bad") is False
        assert verify_otp(redis_conn, "job-window", "founder@example.com", "333333") is False


class TestReportAccessFailClosed:
    def test_missing_secret_denies_released_report(self, monkeypatch):
        monkeypatch.setattr(config, "DATAROOM_REPORT_AUTH_DISABLED", False)
        monkeypatch.setattr(config, "DATAROOM_REPORT_ACCESS_SECRET", "")
        monkeypatch.setattr(config, "DATAROOM_SERVE_REPORT_INLINE", True)
        job = _finished_job({"report_release_status": STATUS_RELEASED})
        assert may_view_report(job, "job-1") is False

    def test_auth_disabled_ignored_in_production(self, monkeypatch):
        monkeypatch.setattr(config, "DATAROOM_ENV", "production")
        monkeypatch.setattr(config, "DATAROOM_REPORT_AUTH_DISABLED", True)
        monkeypatch.setattr(config, "DATAROOM_SERVE_REPORT_INLINE", True)
        from app.report_auth import report_auth_disabled

        assert report_auth_disabled() is False


class TestRenderEscape:
    def test_script_in_scoring_is_escaped(self, tmp_path):
        from scanner.render import render_report
        from scanner.score_runner import load_becaps_fixture

        scoring = load_becaps_fixture()
        scoring["overall"]["verdict_body"] = '<script>alert("x")</script>'
        html = render_report(scoring, lang="en")
        assert "<script>alert" not in html
        assert "&lt;script&gt;" in html


class TestUploadJobTimeout:
    def test_agent_mode_upload_uses_30m_timeout(self, agent_env):
        from app.main import _scan_job_timeout

        assert _scan_job_timeout("upload") == "30m"
        assert _scan_job_timeout("drive") == "10m"