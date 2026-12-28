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