"""Flask routes under APPLICATION_ROOT (/dataroom) and at site root."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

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


@pytest.fixture
def app_at_root(mock_redis_queue, monkeypatch, tmp_path):
    monkeypatch.delenv("APPLICATION_ROOT", raising=False)
    monkeypatch.delenv("SCRIPT_NAME", raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    import scanner.config as cfg

    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfg, "APPLICATION_ROOT", "")
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
    monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(cfg, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))

    from app.main import create_app

    return create_app()


@pytest.fixture
def app_under_dataroom(mock_redis_queue, monkeypatch, tmp_path):
    monkeypatch.setenv("APPLICATION_ROOT", "/dataroom")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    import scanner.config as cfg

    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfg, "APPLICATION_ROOT", "/dataroom")
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
    monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(cfg, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))

    from app.main import create_app

    return create_app()


class TestRootDeployment:
    def test_health_at_root(self, app_at_root):
        client = app_at_root.test_client()
        res = client.get("/health")
        assert res.status_code == 200
        assert res.json["status"] == "ok"

    def test_index_form_action_uses_scan_path(self, app_at_root):
        client = app_at_root.test_client()
        res = client.get("/")
        assert res.status_code == 200
        assert 'action="/scan"' in res.text


class TestDataroomPrefix:
    def test_health_under_prefix(self, app_under_dataroom):
        client = app_under_dataroom.test_client()
        res = client.get("/dataroom/health")
        assert res.status_code == 200
        assert res.json["redis"] is True

    def test_index_under_prefix(self, app_under_dataroom):
        client = app_under_dataroom.test_client()
        res = client.get("/dataroom/")
        assert res.status_code == 200
        assert 'action="/dataroom/scan"' in res.text

    def test_redirect_after_post_uses_prefix(self, app_under_dataroom, mock_redis_queue):
        _, queue = mock_redis_queue
        job = MagicMock()
        job.id = "test-job-id"
        queue.enqueue.return_value = job

        client = app_under_dataroom.test_client()
        res = client.post(
            "/dataroom/scan",
            data={
                "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
                "company_name": "Fixture Co",
                "full_name": "Fixture User",
                "email": "user@fixture.test",
                "phone": "+57 300 111 2222",
                "source_mode": "drive",
            },
            follow_redirects=False,
        )
        assert res.status_code == 302
        assert res.headers["Location"].endswith("/dataroom/status/test-job-id")

    def test_failed_job_hides_traceback(self, app_at_root, mock_redis_queue):
        from unittest.mock import patch

        fake_job = MagicMock()
        fake_job.get_status.return_value = "failed"
        fake_job.is_finished = False
        fake_job.is_failed = True
        fake_job.exc_info = (
            "Traceback (most recent call last):\n"
            '  File "/app/scanner/runner.py", line 72\n'
            "ValueError: Cannot extract Drive folder ID from: 'bad'\n"
        )
        fake_job.meta = {}
        fake_job.result = None

        with patch("app.main.Job") as job_cls:
            job_cls.fetch.return_value = fake_job
            client = app_at_root.test_client()
            res = client.get("/status/bad-job")
            assert res.status_code == 200
            assert "Traceback" not in res.text
            assert "Cannot extract Drive folder ID" in res.text

    def test_status_badge_uses_rq_job_status_value(self, app_at_root, mock_redis_queue):
        from unittest.mock import patch

        from rq.job import JobStatus

        fake_job = MagicMock()
        fake_job.get_status.return_value = JobStatus.FAILED
        fake_job.is_finished = False
        fake_job.is_failed = True
        fake_job.exc_info = "ValueError: boom"
        fake_job.meta = {}
        fake_job.result = None

        with patch("app.main.Job") as job_cls:
            job_cls.fetch.return_value = fake_job
            client = app_at_root.test_client()
            res = client.get("/status/rq-enum-job")
            assert res.status_code == 200
            assert "badge-failed" in res.text
            assert "JobStatus.FAILED" not in res.text
            assert "No se pudo completar" in res.text