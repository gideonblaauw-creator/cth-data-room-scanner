"""Form validation and upload limits for the web app."""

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
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "1024")

    import scanner.config as cfg

    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfg, "APPLICATION_ROOT", "")
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setattr(cfg, "MAX_UPLOAD_BYTES", 1024)
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
    monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(cfg, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))

    from app.main import create_app

    return create_app()


class TestDriveUrlValidation:
    def test_rejects_invalid_drive_url_before_enqueue(self, app_at_root, mock_redis_queue):
        _, queue = mock_redis_queue
        client = app_at_root.test_client()
        res = client.post(
            "/scan",
            data={
                "drive_url": "https://example.com/not-drive",
                "company_name": "Fixture Co",
                "full_name": "Test User",
                "email": "test@fixture.test",
                "phone": "+57 300 000 0000",
                "source_mode": "drive",
            },
        )
        assert res.status_code == 200
        assert "No reconocemos ese enlace" in res.text
        queue.enqueue.assert_not_called()

    def test_rejects_drive_file_url(self, app_at_root, mock_redis_queue):
        _, queue = mock_redis_queue
        client = app_at_root.test_client()
        res = client.post(
            "/scan",
            data={
                "drive_url": "https://drive.google.com/file/d/abcdefghij/view",
                "company_name": "Fixture Co",
                "full_name": "Test User",
                "email": "test@fixture.test",
                "phone": "+57 300 000 0000",
                "source_mode": "drive",
            },
        )
        assert res.status_code == 200
        assert "archivo" in res.text or "file" in res.text.lower()
        queue.enqueue.assert_not_called()

    def test_accepts_valid_folder_url(self, app_at_root, mock_redis_queue):
        _, queue = mock_redis_queue
        job = MagicMock()
        job.id = "valid-job"
        queue.enqueue.return_value = job

        with (
            patch("app.notify.notify_submission") as notify,
            patch("scanner.drive_access_guard.assert_drive_not_publicly_shared"),
        ):
            client = app_at_root.test_client()
            res = client.post(
                "/scan",
                data={
                    "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
                    "company_name": "Fixture Co",
                    "full_name": "Founder Test",
                    "email": "founder@test.com",
                    "phone": "+31 6 12345678",
                    "source_mode": "drive",
                },
                follow_redirects=False,
            )
        assert res.status_code == 302
        notify.assert_called_once()


class TestMaxContentLength:
    def test_413_returns_friendly_page(self, app_at_root):
        client = app_at_root.test_client()
        res = client.post(
            "/scan",
            data={
                "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
                "company_name": "Co",
                "full_name": "Test User",
                "email": "test@fixture.test",
                "phone": "+57 300 000 0000",
                "source_mode": "drive",
                "context_notes": "x" * 2048,
            },
        )
        assert res.status_code == 413
        assert "demasiado grande" in res.text