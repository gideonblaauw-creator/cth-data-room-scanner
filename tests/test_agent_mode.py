"""Agent webhook mode: dispatch, callback, health, and worker isolation."""

from __future__ import annotations

import time
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from app.agent import (
    build_callback_url,
    dispatch_agent_scan,
    fail_agent_job_timeout,
    is_agent_job_timed_out,
    post_agent_webhook,
    process_agent_callback,
    validate_callback_body,
    verify_callback_auth,
    wait_for_agent_callback,
)
from scanner.score_runner import load_becaps_fixture


@pytest.fixture
def agent_env(monkeypatch):
    monkeypatch.setattr("scanner.config.DATAROOM_AI_MODE", "agent")
    monkeypatch.setattr(
        "scanner.config.DATAROOM_AGENT_WEBHOOK_URL",
        "https://api2.cursor.sh/automations/webhook/test",
    )
    monkeypatch.setattr("scanner.config.DATAROOM_AGENT_WEBHOOK_SECRET", "hook-secret")
    monkeypatch.setattr("scanner.config.DATAROOM_CALLBACK_TOKEN", "callback-token")
    monkeypatch.setattr("scanner.config.DATAROOM_AGENT_TIMEOUT_MINUTES", 120)
    monkeypatch.setattr("scanner.config.APPLICATION_ROOT", "/dataroom")
    monkeypatch.setattr(
        "scanner.config.DATAROOM_PUBLIC_BASE_URL", "https://apps.cleantechhub.net"
    )


@pytest.fixture
def mock_redis_queue():
    with (
        patch("app.main.Redis") as redis_cls,
        patch("app.main.Queue") as queue_cls,
    ):
        conn = MagicMock()
        conn.ping.return_value = True
        redis_cls.from_url.return_value = conn
        queue = MagicMock()
        queue_cls.return_value = queue
        yield conn, queue


def _completed_callback(submission_id: str) -> dict:
    result = load_becaps_fixture()
    result["company"]["name"] = "Agent Test Co"
    return {
        "submission_id": submission_id,
        "status": "completed",
        "report_url": "https://drive.google.com/drive/folders/report123",
        "result": result,
    }


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://example.test",
        code,
        "error",
        hdrs=None,
        fp=None,
    )


class TestWebhookDispatch:
    def test_post_retries_then_succeeds(self, agent_env):
        ok = MagicMock(status=202, __enter__=lambda s: s, __exit__=lambda *a: None)
        responses = [_http_error(500), ok]

        with patch("app.agent.time.sleep"), patch(
            "urllib.request.urlopen", side_effect=responses
        ) as open_mock:
            post_agent_webhook({"submission_id": "abc"}, max_attempts=3)
        assert open_mock.call_count == 2

    def test_post_failure_after_retries(self, agent_env):
        with patch("app.agent.time.sleep"), patch(
            "urllib.request.urlopen", side_effect=_http_error(503)
        ):
            with pytest.raises(RuntimeError, match="HTTP 503"):
                post_agent_webhook({"submission_id": "abc"}, max_attempts=3)

    def test_dispatch_payload_includes_callback_and_contact(self, agent_env):
        captured: dict = {}

        def fake_post(payload, max_attempts=3):
            captured.update(payload)

        with patch("app.agent.post_agent_webhook", side_effect=fake_post):
            dispatch_agent_scan(
                submission_id="sub-1",
                company="Co",
                contact="founder@test.com",
                drive_url="https://drive.google.com/drive/folders/abc123",
                lang="en",
                context_notes="seed round",
            )
        assert captured["contact"] == "founder@test.com"
        assert captured["callback_url"] == build_callback_url("sub-1")


class TestCallbackAuthAndValidation:
    def test_verify_callback_auth(self, agent_env):
        assert verify_callback_auth("Bearer callback-token")
        assert not verify_callback_auth("Bearer wrong")
        assert not verify_callback_auth(None)

    def test_validate_id_mismatch(self, agent_env):
        body = _completed_callback("other")
        with pytest.raises(ValueError, match="mismatch"):
            validate_callback_body(body, "expected")

    def test_validate_bad_schema(self, agent_env):
        with pytest.raises(ValueError):
            validate_callback_body({"submission_id": "x", "status": "completed"}, "x")


class TestCallbackRoute:
    @pytest.fixture
    def app_agent(self, agent_env, mock_redis_queue, monkeypatch):
        monkeypatch.setattr("scanner.config.APPLICATION_ROOT", "/dataroom")
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
        from app.main import create_app

        return create_app()

    def test_callback_401(self, app_agent):
        client = app_agent.test_client()
        res = client.post(
            "/dataroom/api/internal/result/job-1",
            json=_completed_callback("job-1"),
        )
        assert res.status_code == 401

    def test_callback_400_bad_schema(self, app_agent, mock_redis_queue):
        fake_job = MagicMock()
        fake_job.meta = {
            "submission": {
                "company_name": "Co",
                "drive_url": "https://drive.google.com/drive/folders/abc",
                "lang": "es",
            }
        }
        with patch("app.main.Job") as job_cls:
            job_cls.fetch.return_value = fake_job
            client = app_agent.test_client()
            res = client.post(
                "/dataroom/api/internal/result/job-1",
                json={"submission_id": "job-1", "status": "completed"},
                headers={"Authorization": "Bearer callback-token"},
            )
        assert res.status_code == 400

    def test_callback_happy_path(self, app_agent, mock_redis_queue, tmp_path, monkeypatch):
        monkeypatch.setattr("scanner.config.OUTPUT_DIR", tmp_path)
        import scanner.config as cfg

        monkeypatch.setattr(cfg, "OUTPUT_DIR", tmp_path)

        fake_job = MagicMock()
        fake_job.meta = {
            "submission": {
                "company_name": "Agent Test Co",
                "drive_url": "https://drive.google.com/drive/folders/abc1234567",
                "lang": "es",
            }
        }
        fake_job.id = "job-1"

        with (
            patch("app.main.Job") as job_cls,
            patch("app.notify.send_mail", return_value=True),
            patch("scanner.pdf.convert", return_value=False),
        ):
            job_cls.fetch.return_value = fake_job
            client = app_agent.test_client()
            body = _completed_callback("job-1")
            res = client.post(
                "/dataroom/api/internal/result/job-1",
                json=body,
                headers={"Authorization": "Bearer callback-token"},
            )
        assert res.status_code == 200
        fake_job.save_meta.assert_called()
        assert fake_job.meta.get("report_url") == body["report_url"]

    def test_callback_idempotent(self, app_agent, mock_redis_queue):
        fake_job = MagicMock()
        fake_job.meta = {"callback_processed": True, "submission": {}}
        with patch("app.main.Job") as job_cls:
            job_cls.fetch.return_value = fake_job
            client = app_agent.test_client()
            res = client.post(
                "/dataroom/api/internal/result/job-1",
                json=_completed_callback("job-1"),
                headers={"Authorization": "Bearer callback-token"},
            )
        assert res.status_code == 200
        assert res.json.get("message") == "already processed"


class TestAgentTimeout:
    def test_timeout_mark_failed(self, agent_env, monkeypatch):
        monkeypatch.setattr("scanner.config.DATAROOM_AGENT_TIMEOUT_MINUTES", 1)
        job = MagicMock()
        job.meta = {
            "agent_pending": True,
            "agent_dispatched_at": time.time() - 120,
        }
        assert is_agent_job_timed_out(job)
        fail_agent_job_timeout(job)
        assert job.meta["callback_processed"] is True
        assert "No agent callback" in job.meta["error"]


class TestFormShareHint:
    def test_agent_mode_shows_bilingual_share_instructions(
        self, agent_env, mock_redis_queue, monkeypatch
    ):
        from app.main import create_app

        app = create_app()
        res = app.test_client().get("/dataroom/")
        assert res.status_code == 200
        assert "Anyone with the link can view" in res.text
        assert "Cualquier persona con el enlace puede ver" in res.text
        assert "service account" not in res.text.lower()


class TestHealthAgentMode:
    def test_health_agent_requires_webhook_config(self, agent_env, mock_redis_queue):
        from app.main import create_app

        app = create_app()
        res = app.test_client().get("/dataroom/health")
        assert res.status_code == 200
        assert res.json["ai_mode"] == "agent"
        assert res.json["ai_ready"] is True
        assert res.json["status"] == "ok"


class TestAgentWorkerSkipsInprocess:
    def test_run_scan_job_agent_no_drive_or_llm(self, agent_env, monkeypatch):
        job = MagicMock()
        job.id = "worker-job"
        job.meta = {}

        def complete_after_dispatch(*_a, **_k):
            job.meta["callback_processed"] = True
            job.meta["error"] = None
            job.result = {
                "summary": "ok",
                "company_name": "Co",
                "overall_score": 3.5,
                "recommendation": "go_phase1",
                "drive_folder_url": "https://drive.example/r",
            }
            return job.result

        with (
            patch("app.tasks.get_current_job", return_value=job),
            patch("app.tasks.dispatch_agent_scan"),
            patch("app.tasks.wait_for_agent_callback", side_effect=complete_after_dispatch),
            patch("scanner.runner.run_scan") as run_scan,
            patch("app.tasks.notify_job_failed") as notify_fail,
        ):
            from app.tasks import run_scan_job

            out = run_scan_job(
                "https://drive.google.com/drive/folders/abc1234567",
                "Co",
                contact="c@test.com",
            )
        run_scan.assert_not_called()
        notify_fail.assert_not_called()
        assert out["overall_score"] == 3.5

    def test_webhook_failure_marks_job_failed(self, agent_env):
        job = MagicMock()
        job.id = "fail-job"
        job.meta = {}
        with (
            patch("app.tasks.get_current_job", return_value=job),
            patch(
                "app.tasks.dispatch_agent_scan",
                side_effect=RuntimeError("Webhook returned HTTP 500"),
            ),
            patch("app.tasks.notify_job_failed") as notify_fail,
        ):
            from app.tasks import run_scan_job

            with pytest.raises(RuntimeError):
                run_scan_job(
                    "https://drive.google.com/drive/folders/abc1234567",
                    "Co",
                )
        notify_fail.assert_called_once()
        assert job.meta["callback_processed"] is True


class TestWaitForCallback:
    def test_wait_returns_when_callback_arrives(self, agent_env, monkeypatch):
        monkeypatch.setattr("scanner.config.DATAROOM_AGENT_TIMEOUT_MINUTES", 1)
        job = MagicMock()
        job.meta = {"callback_processed": False}
        results = [
            {"callback_processed": False},
            {
                "callback_processed": True,
                "error": None,
            },
        ]
        job.result = {"summary": "done"}

        def refresh():
            if results:
                job.meta.update(results.pop(0))

        job.refresh.side_effect = refresh

        with patch("app.agent.time.sleep"):
            payload = wait_for_agent_callback(job)
        assert payload["summary"] == "done"