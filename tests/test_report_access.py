"""Inline report serving and status-page report links."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.agent import META_AGENT_RESULT, META_AGENT_STATE, AGENT_STATE_COMPLETED
from app.report_access import choose_report_link, resolve_safe_report_path
from scanner import config


@pytest.fixture
def inline_env(monkeypatch, tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(config, "OUTPUT_DIR", out)
    monkeypatch.setattr(config, "APPLICATION_ROOT", "/dataroom")
    monkeypatch.setattr(config, "DATAROOM_SERVE_REPORT_INLINE", True)
    return out


def test_resolve_safe_report_path_rejects_outside_output(inline_env, tmp_path):
    outside = tmp_path / "evil.html"
    outside.write_text("<html></html>", encoding="utf-8")
    assert resolve_safe_report_path(str(outside)) is None


def test_choose_report_link_prefers_inline(inline_env):
    report = inline_env / "co-2026-01.html"
    report.write_text("<html><body>ok</body></html>", encoding="utf-8")

    job = MagicMock()
    job.meta = {
        META_AGENT_STATE: AGENT_STATE_COMPLETED,
        "report_html_path": str(report),
        "report_url": "https://docs.google.com/document/d/private/edit",
    }
    link = choose_report_link(job, job_id="uuid-job", rq_result=None)
    assert link == "/dataroom/status/uuid-job/report"


def test_status_route_serves_html(inline_env, monkeypatch):
    report = inline_env / "co-2026-01.html"
    report.write_text("<html><body>report</body></html>", encoding="utf-8")

    monkeypatch.setattr("scanner.config.APPLICATION_ROOT", "/dataroom")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    job = MagicMock()
    job.is_finished = True
    job.is_failed = False
    job.result = {"html_path": str(report)}
    job.meta = {"report_html_path": str(report)}
    job.get_status.return_value = "finished"
    job.refresh = MagicMock()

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
        res = app.test_client().get("/dataroom/status/finished-job/report")

    assert res.status_code == 200
    assert b"report" in res.data