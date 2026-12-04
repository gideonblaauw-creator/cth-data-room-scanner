"""HTTP status page rendering (agent completion)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def status_app(agent_env, monkeypatch):
    monkeypatch.setattr("scanner.config.APPLICATION_ROOT", "/dataroom")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    with patch("app.main.Redis") as redis_cls, patch("app.main.Queue"):
        conn = MagicMock()
        conn.ping.return_value = True
        redis_cls.from_url.return_value = conn
        from app.main import create_app

        yield create_app(), conn


def test_completed_job_shows_report_link_and_friendly_label(status_app):
    app, conn = status_app
    from app.agent import META_AGENT_RESULT, META_AGENT_STATE, AGENT_STATE_COMPLETED

    job = MagicMock()
    job.is_finished = False
    job.is_failed = False
    job.result = None
    job.exc_info = None
    job.get_status.return_value = "started"
    job.meta = {
        META_AGENT_STATE: AGENT_STATE_COMPLETED,
        "report_url": "https://docs.google.com/document/d/abc/edit",
        META_AGENT_RESULT: {
            "company_name": "Acme",
            "overall_score": 3.5,
            "recommendation": "go",
            "drive_folder_url": "https://docs.google.com/document/d/abc/edit",
        },
    }
    job.refresh = MagicMock()

    with patch("app.main.Job") as job_cls, patch(
        "app.main.sweep_agent_timeouts"
    ), patch("app.main.apply_agent_timeout_for_job"):
        job_cls.fetch.return_value = job
        res = app.test_client().get("/dataroom/status/job-xyz")

    assert res.status_code == 200
    assert "Report ready" in res.text
    assert "Open your report" in res.text
    assert 'href="https://docs.google.com/document/d/abc/edit"' in res.text
    assert "/app/" not in res.text
    assert "badge-finished" in res.text