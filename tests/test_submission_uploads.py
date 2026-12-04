"""Upload path, signed URLs, contact fields, and webhook payload tests."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.submission_files import (
    ALLOWED_EXTENSIONS,
    build_signed_upload_url,
    resolve_stored_path,
    save_job_uploads,
    verify_signed_upload,
)
from app.validation import (
    legacy_contact_display,
    validate_email,
    validate_full_name,
    validate_phone,
)
from scanner.local_crawl import crawl_local_uploads


def _valid_contact_fields() -> dict[str, str]:
    return {
        "company_name": "Fixture Co",
        "full_name": "Ada Lovelace",
        "email": "ada@fixture.test",
        "phone": "+57 300 123 4567",
        "lang": "es",
        "ui_lang": "es",
    }


@pytest.fixture
def app_at_root(mock_redis_queue, monkeypatch, tmp_path):
    monkeypatch.delenv("APPLICATION_ROOT", raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    import scanner.config as cfg

    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfg, "APPLICATION_ROOT", "")
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setattr(cfg, "MAX_UPLOAD_BYTES", 50 * 1024 * 1024)
    monkeypatch.setattr(cfg, "MAX_UPLOAD_FILE_BYTES", 25 * 1024 * 1024)
    monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "callback-token")
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
    monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "callback-token")
    monkeypatch.setattr(cfg, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))

    from app.main import create_app

    return create_app()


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


class TestFieldValidation:
    def test_email_and_phone(self):
        assert validate_email("bad") is not None
        assert validate_email("ok@test.com") is None
        assert validate_phone("+1") is not None
        assert validate_phone("+57 300 000 0000") is None
        assert validate_phone("573000000000") is not None
        from app.validation import normalize_phone_e164

        assert normalize_phone_e164("+57 300 123 4567") == "+573001234567"
        assert validate_full_name("A") is not None

    def test_legacy_contact_display(self):
        assert "ada@test.com" in legacy_contact_display(
            full_name="Ada", email="ada@test.com", phone="+57 300"
        )
        assert legacy_contact_display(contact="legacy@test.com") == "legacy@test.com"


class TestUploadStorage:
    def test_rejects_bad_extension(self, monkeypatch, tmp_path):
        import scanner.config as cfg

        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        bad = MagicMock()
        bad.filename = "malware.exe"
        bad.stream = io.BytesIO(b"data")
        _, err = save_job_uploads("job1", [bad])
        assert err and "not allowed" in err.lower()

    def test_path_containment(self, monkeypatch, tmp_path):
        import scanner.config as cfg

        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        job_upload_dir = __import__(
            "app.submission_files", fromlist=["job_upload_dir"]
        ).job_upload_dir
        job_upload_dir("safe-job")
        assert resolve_stored_path("safe-job", "../etc/passwd") is None

    def test_signed_url_roundtrip(self, agent_env, monkeypatch, tmp_path):
        import scanner.config as cfg

        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        exp = 9_999_999_999
        url = build_signed_upload_url("jid", "deck.pdf", exp=exp)
        assert "sig=" in url
        sig = url.split("sig=")[1]
        assert verify_signed_upload("jid", "deck.pdf", exp, sig)


class TestFormUploadPath:
    def test_upload_only_enqueue(self, app_at_root, mock_redis_queue, monkeypatch, tmp_path):
        import scanner.config as cfg

        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        _, queue = mock_redis_queue
        job = MagicMock()
        job.id = "upload-job"
        queue.enqueue.return_value = job

        with patch("app.notify.notify_submission") as notify:
            res = app_at_root.test_client().post(
                "/scan",
                data={
                    **_valid_contact_fields(),
                    "source_mode": "upload",
                    "drive_url": "",
                    "dataroom_files": (io.BytesIO(b"%PDF-1.4\n"), "deck.pdf"),
                },
                content_type="multipart/form-data",
                follow_redirects=False,
            )
        assert res.status_code == 302
        notify.assert_called_once()
        kwargs = notify.call_args.kwargs
        assert kwargs["email"] == "ada@fixture.test"
        assert kwargs["source_mode"] == "upload"
        enqueue_args = queue.enqueue.call_args[0]
        assert enqueue_args[9] == "upload"


class TestDriveRegression:
    def test_drive_still_works(self, app_at_root, mock_redis_queue):
        _, queue = mock_redis_queue
        job = MagicMock()
        job.id = "drive-job"
        queue.enqueue.return_value = job
        with patch("app.notify.notify_submission"):
            res = app_at_root.test_client().post(
                "/scan",
                data={
                    **_valid_contact_fields(),
                    "source_mode": "drive",
                    "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
                },
                follow_redirects=False,
            )
        assert res.status_code == 302
        assert queue.enqueue.call_args[0][9] == "drive"


class TestWebhookPayload:
    def test_includes_contact_and_uploads(self, agent_env):
        from app.agent import dispatch_agent_scan

        captured: dict = {}

        def fake_post(payload, max_attempts=3):
            captured.update(payload)

        with patch("app.agent.post_agent_webhook", side_effect=fake_post):
            dispatch_agent_scan(
                submission_id="sub-1",
                company="Co",
                contact="Ada — ada@test.com — +57",
                drive_url="",
                lang="en",
                context_notes="",
                full_name="Ada",
                email="ada@test.com",
                phone="+57 300",
                source="upload",
                uploaded_files=[{"name": "a.pdf", "url": "https://example.test/signed"}],
            )
        assert captured["full_name"] == "Ada"
        assert captured["email"] == "ada@test.com"
        assert captured["uploaded_files"][0]["name"] == "a.pdf"


class TestSignedUploadHttpRoute:
    def test_valid_signature_serves_file(self, app_at_root, monkeypatch, tmp_path):
        import scanner.config as cfg
        import time

        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "route-secret")
        from app.submission_files import build_signed_upload_url, job_upload_dir

        job_id = "http-job"
        dest = job_upload_dir(job_id) / "deck.pdf"
        dest.write_bytes(b"%PDF-1.4")
        exp = int(time.time()) + 3600
        from urllib.parse import urlparse

        url = build_signed_upload_url(job_id, "deck.pdf", exp=exp)
        parsed = urlparse(url)
        req_path = parsed.path + "?" + parsed.query

        res = app_at_root.test_client().get(req_path)
        assert res.status_code == 200
        assert res.data.startswith(b"%PDF")

    def test_wrong_signature_401(self, app_at_root, monkeypatch, tmp_path):
        import scanner.config as cfg
        import time

        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "route-secret")
        from app.submission_files import job_upload_dir

        job_id = "bad-sig-job"
        (job_upload_dir(job_id) / "deck.pdf").write_bytes(b"x")
        exp = int(time.time()) + 3600
        client = app_at_root.test_client()
        res = client.get(
            f"/api/internal/uploads/{job_id}/deck.pdf?exp={exp}&sig=deadbeef"
        )
        assert res.status_code == 401

    def test_expired_signature_401(self, app_at_root, monkeypatch, tmp_path):
        import scanner.config as cfg

        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "route-secret")
        from app.submission_files import build_signed_upload_url, job_upload_dir

        job_id = "exp-job"
        (job_upload_dir(job_id) / "deck.pdf").write_bytes(b"x")
        url = build_signed_upload_url(job_id, "deck.pdf", exp=1)
        from urllib.parse import urlparse

        parsed = urlparse(url)
        res = app_at_root.test_client().get(parsed.path + "?" + parsed.query)
        assert res.status_code == 401


class TestLocalCrawl:
    def test_crawl_local_builds_tree(self, tmp_path):
        (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4")
        tree = crawl_local_uploads(tmp_path, job_id="j1", company_name="Co")
        assert tree["total_files"] == 1
        assert tree["folder_id"] == "upload:j1"