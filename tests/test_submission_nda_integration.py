"""NDA re-queue and privacy gates with real RQ jobs on fakeredis."""

from __future__ import annotations

import io
from unittest.mock import MagicMock, patch

import fakeredis
import pytest
from rq import Queue
from rq.job import Job
from rq.worker import SimpleWorker

import scanner.config as cfg
from app.privacy_authorization_store import load_authorization_record, persist_authorization_record
from app.submission_gates import confirm_nda_for_job
from app.submission_meta import build_submission_record, persist_submission_on_job
from app.tasks import enqueue_scan_from_submission, run_scan_job
from scanner.config import RQ_QUEUE_NAME


@pytest.fixture
def fake_redis():
    return fakeredis.FakeRedis()


@pytest.fixture
def nda_integration_env(fake_redis, monkeypatch, tmp_path):
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://fakeredis/0")
    monkeypatch.setattr(cfg, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
    monkeypatch.setattr(cfg, "nda_gate_enabled", lambda: True)
    monkeypatch.setattr(cfg, "privacy_authorization_required", lambda: True)
    monkeypatch.setattr(cfg, "DATAROOM_NDA_GATE_ENABLED", True)

    def _from_url(_url):
        return fake_redis

    monkeypatch.setattr("redis.Redis.from_url", _from_url)
    monkeypatch.setattr("app.tasks.Redis.from_url", _from_url)
    return fake_redis


def _run_worker(fake_redis) -> None:
    q = Queue(RQ_QUEUE_NAME, connection=fake_redis)
    SimpleWorker([q], connection=fake_redis).work(burst=True)


def _persist_privacy_auth(fake_redis, job_id: str, submission: dict) -> None:
    persist_authorization_record(
        fake_redis,
        job_id,
        {
            "privacy_authorization_at": submission.get("privacy_authorization_at"),
            "privacy_notice_version": submission.get("privacy_notice_version"),
            "marketing_consent": submission.get("marketing_consent"),
            "company_name": submission.get("company_name"),
            "email": submission.get("email"),
        },
    )


def _base_submission(**overrides):
    record = build_submission_record(
        company_name="NDA Co",
        full_name="Ada Lovelace",
        email="ada@test.example",
        phone="",
        contact="ada@test.example",
        drive_url="https://drive.google.com/drive/folders/abcdefghij",
        lang="es",
        context_notes="",
        source_mode="drive",
        privacy_authorization_at="2026-12-28T12:00:00+00:00",
        privacy_notice_version="2026-12-28",
        marketing_consent=True,
    )
    record.update(overrides)
    return record


class TestNdaRequeueIntegration:
    def test_drive_confirm_starts_scan_with_preserved_meta(self, nda_integration_env, monkeypatch):
        fake_redis = nda_integration_env
        job_id = "nda-drive-job"
        q = Queue(RQ_QUEUE_NAME, connection=fake_redis)

        submission = _base_submission(source_mode="drive")
        job = q.enqueue(
            run_scan_job,
            submission["drive_url"],
            submission["company_name"],
            submission["lang"],
            submission["context_notes"],
            submission["contact"],
            submission["full_name"],
            submission["email"],
            submission["phone"],
            submission["source_mode"],
            job_id=job_id,
            meta={"submission": submission},
        )
        persist_submission_on_job(job, submission)
        _persist_privacy_auth(fake_redis, job_id, submission)

        with patch("scanner.drive_access_guard.assert_drive_not_publicly_shared"):
            _run_worker(fake_redis)

        job = Job.fetch(job_id, connection=fake_redis)
        assert job.is_finished
        assert job.result.get("scan_state") == "awaiting_nda_confirmation"
        assert job.meta["submission"]["privacy_notice_version"] == "2026-12-28"
        assert job.meta["submission"]["marketing_consent"] is True

        confirm_nda_for_job(job, reviewer="reviewer@cth.test")
        enqueue_scan_from_submission(q, job)

        scan_calls = []

        def _fake_scan(req):
            scan_calls.append(req)
            from scanner.runner import ScanResult

            return ScanResult(
                company_name=req.company_name,
                slug="nda-co",
                scan_date="2026-12-28",
                overall_score=3.0,
                recommendation="go",
                html_path="/tmp/x.html",
                pdf_path=None,
            )

        with (
            patch("app.tasks.run_scan", side_effect=_fake_scan),
            patch("app.tasks.notify_job_finished"),
            patch("scanner.drive_access_guard.assert_drive_not_publicly_shared"),
        ):
            _run_worker(fake_redis)

        job = Job.fetch(job_id, connection=fake_redis)
        assert scan_calls, "scan should run after NDA confirmation"
        sub = job.meta["submission"]
        assert sub.get("nda_confirmed_at")
        assert sub["privacy_authorization_at"]
        assert sub["privacy_notice_version"] == "2026-12-28"
        assert sub["marketing_consent"] is True

    def test_upload_confirm_preserves_files(self, nda_integration_env, monkeypatch, tmp_path):
        fake_redis = nda_integration_env
        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        job_id = "nda-upload-job"
        q = Queue(RQ_QUEUE_NAME, connection=fake_redis)

        from app.submission_files import job_upload_dir

        upload_path = job_upload_dir(job_id)
        upload_path.mkdir(parents=True, exist_ok=True)
        (upload_path / "deck.pdf").write_bytes(b"%PDF-1.4\n")

        submission = _base_submission(
            source_mode="upload",
            drive_url="",
            upload_file_names=["deck.pdf"],
            upload_folder_id=f"upload:{job_id}",
        )
        job = q.enqueue(
            run_scan_job,
            "",
            submission["company_name"],
            submission["lang"],
            submission["context_notes"],
            submission["contact"],
            submission["full_name"],
            submission["email"],
            submission["phone"],
            "upload",
            job_id=job_id,
            meta={"submission": submission},
        )
        persist_submission_on_job(job, submission)
        _persist_privacy_auth(fake_redis, job_id, submission)

        _run_worker(fake_redis)
        job = Job.fetch(job_id, connection=fake_redis)
        assert job.result.get("scan_state") == "awaiting_nda_confirmation"
        assert list(job_upload_dir(job_id).iterdir())

        confirm_nda_for_job(job, reviewer="reviewer@cth.test")
        enqueue_scan_from_submission(q, job)

        with (
            patch("app.tasks.run_scan") as run_scan,
            patch("app.tasks.notify_job_finished"),
        ):
            from scanner.runner import ScanResult

            run_scan.return_value = ScanResult(
                company_name="NDA Co",
                slug="nda-co",
                scan_date="2026-12-28",
                overall_score=3.0,
                recommendation="go",
                html_path="/tmp/x.html",
                pdf_path=None,
            )
            _run_worker(fake_redis)

        req = run_scan.call_args[0][0]
        assert req.local_upload_dir == str(job_upload_dir(job_id))
        assert req.upload_job_id == job_id


def _immediate_queue_factory(fake_redis):
    def factory(name, connection):
        q = Queue(name, connection=connection)
        base_enqueue = q.enqueue

        def enqueue_and_run(*args, **kwargs):
            job = base_enqueue(*args, **kwargs)
            SimpleWorker([q], connection=connection).work(burst=True)
            return job

        q.enqueue = enqueue_and_run  # type: ignore[method-assign]
        return q

    return factory


@pytest.fixture
def web_form_integration_env(fake_redis, monkeypatch, tmp_path):
    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://fakeredis/0")
    monkeypatch.setattr(cfg, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
    monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(cfg, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))
    monkeypatch.setattr(cfg, "DATAROOM_GROWTH_DESK_ENABLED", False)
    monkeypatch.setattr(cfg, "DATAROOM_PRIVACY_NOTICE_URL", "https://example.test/privacy")
    monkeypatch.setattr(cfg, "nda_gate_enabled", lambda: True)
    monkeypatch.setattr(cfg, "privacy_authorization_required", lambda: True)
    monkeypatch.setattr(cfg, "DATAROOM_NDA_GATE_ENABLED", True)

    def _from_url(_url):
        return fake_redis

    monkeypatch.setattr("redis.Redis.from_url", _from_url)
    monkeypatch.setattr("app.main.Redis.from_url", _from_url)
    monkeypatch.setattr("app.tasks.Redis.from_url", _from_url)
    monkeypatch.setattr(
        "app.main.Queue",
        _immediate_queue_factory(fake_redis),
    )

    from app.main import create_app

    return create_app(), fake_redis


def _privacy_form_fields(**extra: str) -> dict[str, str]:
    return {
        "company_name": "Web Form Co",
        "full_name": "Test User",
        "email": "web@test.example",
        "phone": "+57 300 123 4567",
        "context_notes": "Founder context for legal",
        "privacy_consent": "1",
        **extra,
    }


class TestWebFormSubmissionOrdering:
    def test_drive_full_sequence_with_immediate_worker(self, web_form_integration_env):
        app, fake_redis = web_form_integration_env
        drive_url = "https://drive.google.com/drive/folders/abcdefghij"
        with (
            patch("app.notify.notify_submission"),
            patch("scanner.drive_access_guard.assert_drive_not_publicly_shared"),
        ):
            res = app.test_client().post(
                "/scan",
                data=_privacy_form_fields(
                    source_mode="drive",
                    drive_url=drive_url,
                ),
                follow_redirects=False,
            )
        assert res.status_code == 302
        job_id = res.location.rstrip("/").rsplit("/", 1)[-1]
        assert load_authorization_record(fake_redis, job_id) is not None

        job = Job.fetch(job_id, connection=fake_redis)
        assert job.is_finished
        assert job.result.get("scan_state") == "awaiting_nda_confirmation"
        sub = job.meta["submission"]
        assert sub["context_notes"] == "Founder context for legal"
        assert sub["privacy_notice_version"]
        assert sub.get("privacy_authorization_at")

        confirm_nda_for_job(job, reviewer="reviewer@cth.test")
        q = Queue(RQ_QUEUE_NAME, connection=fake_redis)
        enqueue_scan_from_submission(q, job)

        with (
            patch("app.tasks.run_scan") as run_scan,
            patch("app.tasks.notify_job_finished"),
            patch("scanner.drive_access_guard.assert_drive_not_publicly_shared"),
        ):
            from scanner.runner import ScanResult

            run_scan.return_value = ScanResult(
                company_name="Web Form Co",
                slug="web-form-co",
                scan_date="2026-12-28",
                overall_score=3.0,
                recommendation="go",
                html_path="/tmp/x.html",
                pdf_path=None,
            )
            _run_worker(fake_redis)

        assert run_scan.called
        job = Job.fetch(job_id, connection=fake_redis)
        sub = job.meta["submission"]
        assert sub.get("nda_confirmed_at")
        assert sub["context_notes"] == "Founder context for legal"
        assert sub["privacy_authorization_at"]
        assert load_authorization_record(fake_redis, job_id) is not None

    def test_upload_full_sequence_with_immediate_worker(
        self, web_form_integration_env, monkeypatch, tmp_path
    ):
        app, fake_redis = web_form_integration_env
        monkeypatch.setattr(cfg, "UPLOAD_DATA_DIR", tmp_path / "uploads")
        with patch("app.notify.notify_submission"):
            res = app.test_client().post(
                "/scan",
                data={
                    **_privacy_form_fields(source_mode="upload", drive_url=""),
                    "dataroom_files": (io.BytesIO(b"%PDF-1.4\n"), "deck.pdf"),
                },
                content_type="multipart/form-data",
                follow_redirects=False,
            )
        assert res.status_code == 302
        job_id = res.location.rstrip("/").rsplit("/", 1)[-1]

        from app.submission_files import job_upload_dir

        job = Job.fetch(job_id, connection=fake_redis)
        assert job.is_finished
        assert job.result.get("scan_state") == "awaiting_nda_confirmation"
        sub = job.meta["submission"]
        assert sub["source_mode"] == "upload"
        assert sub.get("upload_folder_id") == f"upload:{job_id}"
        assert "deck.pdf" in sub.get("upload_file_names", [])
        assert list(job_upload_dir(job_id).iterdir())

        confirm_nda_for_job(job, reviewer="reviewer@cth.test")
        q = Queue(RQ_QUEUE_NAME, connection=fake_redis)
        enqueue_scan_from_submission(q, job)

        with (
            patch("app.tasks.run_scan") as run_scan,
            patch("app.tasks.notify_job_finished"),
        ):
            from scanner.runner import ScanResult

            run_scan.return_value = ScanResult(
                company_name="Web Form Co",
                slug="web-form-co",
                scan_date="2026-12-28",
                overall_score=3.0,
                recommendation="go",
                html_path="/tmp/x.html",
                pdf_path=None,
            )
            _run_worker(fake_redis)

        req = run_scan.call_args[0][0]
        assert req.local_upload_dir == str(job_upload_dir(job_id))
        assert req.upload_job_id == job_id
        job = Job.fetch(job_id, connection=fake_redis)
        assert job.meta["submission"]["context_notes"] == "Founder context for legal"


@pytest.fixture
def agent_fakeredis_env(agent_env, fake_redis, monkeypatch, tmp_path):
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://fakeredis/0")
    monkeypatch.setattr(cfg, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(cfg, "DATAROOM_AGENT_TIMEOUT_MINUTES", 120)

    def _from_url(_url):
        return fake_redis

    monkeypatch.setattr("redis.Redis.from_url", _from_url)
    monkeypatch.setattr("app.tasks.Redis.from_url", _from_url)
    monkeypatch.setattr("app.main.Redis.from_url", _from_url)
    return fake_redis


class TestAgentCallbackDriveAccess:
    def test_rejects_completed_without_drive_access_verified(
        self, agent_fakeredis_env, agent_env
    ):
        fake_redis = agent_fakeredis_env
        from tests.test_agent_fakeredis import _enqueue_dispatched_job
        from scanner.score_runner import load_becaps_fixture

        job = _enqueue_dispatched_job(fake_redis, job_id="no-verify-job")
        assert job.is_finished

        from app.main import create_app

        result = load_becaps_fixture()
        body = {
            "submission_id": "no-verify-job",
            "status": "completed",
            "report_url": "https://drive.google.com/drive/folders/report-x",
            "result": result,
        }
        app = create_app()
        res = app.test_client().post(
            "/dataroom/api/internal/result/no-verify-job",
            json=body,
            headers={"Authorization": "Bearer callback-token"},
        )
        assert res.status_code == 400
        assert "drive_access_verified" in (res.get_json() or {}).get("error", "")