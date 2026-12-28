"""Integration tests: real RQ Job on fakeredis (agent mode)."""

from __future__ import annotations

import time
from unittest.mock import patch

import fakeredis
import pytest
from rq import Queue
from rq.job import Job
from rq.worker import SimpleWorker

from app.agent import (
    AGENT_STATE_AWAITING,
    AGENT_STATE_COMPLETED,
    AGENT_STATE_FAILED,
    META_AGENT_DISPATCHED_AT,
    META_AGENT_RESULT,
    META_AGENT_STATE,
    sweep_agent_timeouts,
)
from scanner.config import RQ_QUEUE_NAME
from scanner.score_runner import load_becaps_fixture


@pytest.fixture
def fake_redis():
    return fakeredis.FakeRedis()


@pytest.fixture
def agent_integration_env(agent_env, fake_redis, monkeypatch, tmp_path):
    import scanner.config as cfg

    monkeypatch.setattr(cfg, "REDIS_URL", "redis://fakeredis/0")
    monkeypatch.setattr(cfg, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(cfg, "DATAROOM_AGENT_TIMEOUT_MINUTES", 120)

    def _from_url(_url):
        return fake_redis

    monkeypatch.setattr("redis.Redis.from_url", _from_url)
    monkeypatch.setattr("app.tasks.Redis.from_url", _from_url)
    monkeypatch.setattr("app.main.Redis.from_url", _from_url)
    return fake_redis


def _drive_url() -> str:
    return "https://drive.google.com/drive/folders/abc1234567"


def _enqueue_dispatched_job(fake_redis, job_id: str = "rq-agent-job-1"):
    from app.tasks import run_scan_job

    q = Queue(RQ_QUEUE_NAME, connection=fake_redis)
    with patch("app.agent.post_agent_webhook"):
        q.enqueue(
            run_scan_job,
            _drive_url(),
            "Integration Co",
            "es",
            "",
            "founder@test.com",
            job_id=job_id,
        )
        worker = SimpleWorker([q], connection=fake_redis)
        worker.work(burst=True)
    return Job.fetch(job_id, connection=fake_redis)


def _callback_body(submission_id: str) -> dict:
    result = load_becaps_fixture()
    result["company"]["name"] = "Integration Co"
    return {
        "submission_id": submission_id,
        "status": "completed",
        "report_url": "https://drive.google.com/drive/folders/report-int",
        "drive_access_verified": True,
        "result": result,
    }


class TestAgentFakeredisIntegration:
    def test_dispatch_returns_immediately(self, agent_integration_env):
        fake_redis = agent_integration_env
        job = _enqueue_dispatched_job(fake_redis)
        assert job.is_finished
        assert job.meta[META_AGENT_STATE] == AGENT_STATE_AWAITING
        assert fake_redis.sismember("cth:agent:pending_jobs", job.id)

    def test_callback_success_stores_meta_and_200(
        self, agent_integration_env, tmp_path
    ):
        fake_redis = agent_integration_env
        import scanner.config as cfg

        cfg.OUTPUT_DIR = tmp_path

        job = _enqueue_dispatched_job(fake_redis, job_id="cb-job-1")

        from app.main import create_app

        app = create_app()
        with patch("app.notify.send_mail", return_value=True), patch(
            "scanner.pdf.convert", return_value=False
        ), patch("app.agent.share_report_resource", return_value=__import__("scanner.report_share", fromlist=["ReportShareResult"]).ReportShareResult()):
            client = app.test_client()
            res = client.post(
                "/dataroom/api/internal/result/cb-job-1",
                json=_callback_body("cb-job-1"),
                headers={"Authorization": "Bearer callback-token"},
            )
        assert res.status_code == 200

        job.refresh()
        stored = job.meta[META_AGENT_RESULT]
        assert isinstance(stored, dict)
        assert stored["drive_folder_url"] == "https://drive.google.com/drive/folders/report-int"
        assert job.meta[META_AGENT_STATE] == AGENT_STATE_COMPLETED
        assert not fake_redis.sismember("cth:agent:pending_jobs", job.id)

    def test_repeat_callback_idempotent(self, agent_integration_env, tmp_path):
        fake_redis = agent_integration_env
        import scanner.config as cfg

        cfg.OUTPUT_DIR = tmp_path
        _enqueue_dispatched_job(fake_redis, job_id="idem-job")

        from app.main import create_app

        app = create_app()
        headers = {"Authorization": "Bearer callback-token"}
        body = _callback_body("idem-job")
        _share_ok = __import__(
            "scanner.report_share", fromlist=["ReportShareResult"]
        ).ReportShareResult()
        with patch("app.notify.send_mail", return_value=True) as mail_mock, patch(
            "scanner.pdf.convert", return_value=False
        ), patch("app.agent.share_report_resource", return_value=_share_ok):
            client = app.test_client()
            assert client.post(
                "/dataroom/api/internal/result/idem-job", json=body, headers=headers
            ).status_code == 200
            assert client.post(
                "/dataroom/api/internal/result/idem-job", json=body, headers=headers
            ).status_code == 200
        assert mail_mock.call_count == 1

    def test_timeout_sweep_marks_overdue_failed(self, agent_integration_env, monkeypatch):
        fake_redis = agent_integration_env
        monkeypatch.setattr("scanner.config.DATAROOM_AGENT_TIMEOUT_MINUTES", 1)

        job = _enqueue_dispatched_job(fake_redis, job_id="late-job")
        job.meta[META_AGENT_DISPATCHED_AT] = time.time() - 120
        job.save_meta()

        assert sweep_agent_timeouts(fake_redis) == 1
        job.refresh()
        assert job.meta[META_AGENT_STATE] == AGENT_STATE_FAILED
        assert "No agent callback" in job.meta["error"]
        assert not fake_redis.sismember("cth:agent:pending_jobs", job.id)

    def test_status_page_reads_stored_result(self, agent_integration_env, tmp_path):
        fake_redis = agent_integration_env
        import scanner.config as cfg

        cfg.OUTPUT_DIR = tmp_path
        _enqueue_dispatched_job(fake_redis, job_id="status-job")

        from app.main import create_app

        app = create_app()
        with patch("app.notify.send_mail", return_value=True), patch(
            "scanner.pdf.convert", return_value=False
        ), patch("app.agent.share_report_resource", return_value=__import__("scanner.report_share", fromlist=["ReportShareResult"]).ReportShareResult()):
            client = app.test_client()
            client.post(
                "/dataroom/api/internal/result/status-job",
                json=_callback_body("status-job"),
                headers={"Authorization": "Bearer callback-token"},
            )
            res = client.get("/dataroom/status/status-job")

        assert res.status_code == 200
        assert "badge-finished" in res.text
        assert "Informe listo" in res.text
        assert "Abrir informe" in res.text