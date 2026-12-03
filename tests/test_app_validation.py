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
def app_at_root(mock_redis_queue, monkeypatch):
    monkeypatch.delenv("APPLICATION_ROOT", raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "1024")

    import scanner.config as cfg

    monkeypatch.setattr(cfg, "APPLICATION_ROOT", "")
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setattr(cfg, "MAX_UPLOAD_BYTES", 1024)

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
            },
        )
        assert res.status_code == 200
        assert "No reconocemos ese enlace" in res.text
        queue.enqueue.assert_not_called()

    def test_accepts_valid_folder_url(self, app_at_root, mock_redis_queue):
        _, queue = mock_redis_queue
        job = MagicMock()
        job.id = "valid-job"
        queue.enqueue.return_value = job

        with patch("app.notify.notify_submission") as notify:
            client = app_at_root.test_client()
            res = client.post(
                "/scan",
                data={
                    "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
                    "company_name": "Fixture Co",
                    "contact": "founder@test.com",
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
                "context_notes": "x" * 2048,
            },
        )
        assert res.status_code == 413
        assert "demasiado grande" in res.text