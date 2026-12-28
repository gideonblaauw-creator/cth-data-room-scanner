"""Submission persistence on enqueue and worker."""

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
    import scanner.config as cfg

    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfg, "APPLICATION_ROOT", "")
    monkeypatch.setattr(cfg, "MAX_UPLOAD_BYTES", 50 * 1024 * 1024)
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
    monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(cfg, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))
    monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "callback-token")

    from app.main import create_app

    return create_app()


def _form_fields() -> dict[str, str]:
    return {
        "company_name": "Meta Co",
        "full_name": "Test User",
        "email": "founder@meta.test",
        "phone": "+57 300 123 4567",
        "source_mode": "drive",
        "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
    }


def test_enqueue_persists_submission_meta(app_at_root, mock_redis_queue):
    _, queue = mock_redis_queue
    job = MagicMock()
    job.id = "meta-job-1"
    queue.enqueue.return_value = job

    with (
        patch("app.main.persist_submission_on_job") as persist,
        patch("app.notify.notify_submission"),
        patch("app.growth_desk.on_submission_enqueued"),
    ):
        res = app_at_root.test_client().post("/scan", data=_form_fields(), follow_redirects=False)
    assert res.status_code == 302
    persist.assert_called_once()
    persisted_job, record = persist.call_args[0]
    assert persisted_job.id == "meta-job-1"
    assert record["full_name"] == "Test User"
    assert record["email"] == "founder@meta.test"
    assert record["phone"] == "+573001234567"
    assert record["source_mode"] == "drive"


def test_worker_ensure_submission_when_missing(monkeypatch, tmp_path):
    import scanner.config as cfg

    monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
    monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "tok")

    job = MagicMock()
    job.meta = {}
    job.id = "worker-1"

    from app.tasks import _ensure_submission_meta

    record = _ensure_submission_meta(
        job,
        job_id="worker-1",
        company_name="Co",
        full_name="A",
        email="a@t.com",
        phone="+573000000000",
        contact="A — a@t.com — +573000000000",
        drive_url="https://drive.google.com/drive/folders/abcdefghij",
        lang="es",
        context_notes="",
        source_mode="drive",
    )
    assert record["company_name"] == "Co"
    job.save_meta.assert_called()