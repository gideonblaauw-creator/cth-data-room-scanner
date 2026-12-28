"""Growth desk Monday/Slack sync with mocked HTTP."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

import scanner.config as cfg
from app.growth_desk.sync import (
    on_review_released,
    on_scan_complete,
    on_submission_enqueued,
    sweep_growth_desk_retries,
)
from app.growth_desk.verdicts import recommendation_to_fit_go, recommendation_to_verdict
from app.privacy_consent import has_recorded_authorization


@pytest.fixture
def growth_env(monkeypatch):
    monkeypatch.setattr(cfg, "DATAROOM_GROWTH_DESK_ENABLED", True)
    monkeypatch.setattr(cfg, "MONDAY_API_TOKEN", "test-monday-token")
    monkeypatch.setattr(cfg, "MONDAY_BOARD_ID", "18442591481")
    monkeypatch.setattr(cfg, "DATAROOM_GROWTH_SLACK_WEBHOOK_URL", "https://hooks.slack.test/abc")
    monkeypatch.setattr(cfg, "DATAROOM_PUBLIC_BASE_URL", "https://apps.example.test")
    monkeypatch.setattr(cfg, "APPLICATION_ROOT", "/dataroom")
    monkeypatch.setattr(cfg, "REDIS_URL", "redis://localhost:6379/0")


def _job_with_submission(**submission_overrides):
    job = MagicMock()
    job.id = "11111111-2222-3333-4444-555555555555"
    submission = {
        "company_name": "Synthetic Startup",
        "full_name": "Test Founder",
        "email": "founder@synthetic.test",
        "privacy_authorization_at": "2026-12-28T12:00:00+00:00",
        "privacy_notice_version": "2026-12-28",
        "marketing_consent": False,
    }
    submission.update(submission_overrides)
    job.meta = {"submission": submission}
    job.is_finished = False
    job.result = None
    job.save_meta = MagicMock()
    return job


class TestVerdictMapping:
    def test_recommendation_labels(self):
        assert recommendation_to_verdict("go_phase1") == "Strong"
        assert recommendation_to_verdict("tier2") == "Maybe"
        assert recommendation_to_verdict("decline") == "No"
        assert recommendation_to_fit_go("go_phase1") == "GO"
        assert recommendation_to_fit_go("tier2") == ""


class TestGrowthDeskSync:
    def test_skips_without_authorization(self, growth_env):
        job = _job_with_submission()
        job.meta["submission"].pop("privacy_authorization_at")
        on_submission_enqueued(job)
        job.save_meta.assert_not_called()

    def test_skips_manually_queued_job_without_submission_meta(self, growth_env):
        """Operator/RQ enqueue without meta['submission'] must not open Monday or Slack intake."""
        job = MagicMock()
        job.id = "manual-rq-job-0000-0000-0000-000000000001"
        job.meta = {}
        with (
            patch("app.growth_desk.monday.create_submission_item") as create,
            patch("app.growth_desk.slack.post_growth_slack_message") as slack,
        ):
            on_submission_enqueued(job)
        create.assert_not_called()
        slack.assert_not_called()
        job.save_meta.assert_not_called()

    def test_intake_creates_monday_and_slack(self, growth_env):
        job = _job_with_submission()
        monday_calls = []
        slack_calls = []

        def fake_graphql(query, variables):
            monday_calls.append((query, variables))
            return {"create_item": {"id": "monday-item-99"}}

        def capture_slack(**kwargs):
            slack_calls.append(kwargs)

        with (
            patch("app.growth_desk.monday._graphql", side_effect=fake_graphql),
            patch("app.growth_desk.slack.post_growth_slack_message", side_effect=capture_slack),
        ):
            on_submission_enqueued(job)

        assert monday_calls
        col_json = monday_calls[0][1]["columnValues"]
        cols = json.loads(col_json)
        assert cols[cfg.MONDAY_COL_SOURCE_APP] == "DataroomScanner"
        assert cols[cfg.MONDAY_COL_EMAIL]["email"] == "founder@synthetic.test"
        assert "11111111" in cols[cfg.MONDAY_COL_SUBMISSION_ID]
        assert slack_calls
        assert "DataroomScanner" in slack_calls[0]["text"]
        assert "Synthetic" not in slack_calls[0]["text"]
        assert "founder@" not in slack_calls[0]["text"]
        saved = job.save_meta.call_args is not None
        assert saved
        assert job.meta["growth_desk"]["monday_item_id"] == "monday-item-99"

    def test_intake_idempotent_on_retry(self, growth_env):
        job = _job_with_submission()
        job.meta["growth_desk"] = {
            "monday_item_id": "existing-item",
            "intake_slack_sent": True,
        }
        with (
            patch("app.growth_desk.monday.update_submission_item") as upd,
            patch("app.growth_desk.slack.post_growth_slack_message") as slack,
        ):
            on_submission_enqueued(job)
        upd.assert_called_once()
        slack.assert_not_called()

    def test_scan_complete_updates_verdict(self, growth_env):
        job = _job_with_submission()
        job.meta["growth_desk"] = {"monday_item_id": "item-1", "intake_slack_sent": True}
        with (
            patch("app.growth_desk.monday.update_submission_item") as upd,
            patch("app.growth_desk.slack.alert_scan_complete") as slack,
        ):
            on_scan_complete(job, recommendation="tier2", pending_review=True)
        upd.assert_called()
        assert upd.call_args.kwargs["verdict"] == "Maybe"
        slack.assert_called_once()

    def test_review_released_does_not_set_fit_go(self, growth_env):
        job = _job_with_submission()
        job.is_finished = True
        job.result = {"recommendation": "go_phase1"}
        job.meta["growth_desk"] = {
            "monday_item_id": "item-1",
            "phases": {"scan_complete": "ok"},
        }
        with (
            patch("app.growth_desk.monday.update_submission_item") as upd,
            patch("app.growth_desk.slack.alert_review_released"),
        ):
            on_review_released(job, recommendation="go_phase1")
        assert "fit_go" not in (upd.call_args.kwargs or {})

    def test_failure_queues_retry_and_emails_once(self, growth_env, monkeypatch):
        job = _job_with_submission()
        redis_mock = MagicMock()
        monkeypatch.setattr("app.growth_desk.sync._redis_conn", lambda: redis_mock)

        with (
            patch(
                "app.growth_desk.monday.create_submission_item",
                side_effect=RuntimeError("monday down"),
            ),
            patch("app.growth_desk.sync.send_mail_to_address", return_value=True) as mail,
        ):
            on_submission_enqueued(job)

        redis_mock.zadd.assert_called_once()
        mail.assert_called_once()
        assert job.meta["growth_desk"]["failure_email_sent"] is True

    def test_has_recorded_authorization_gate(self):
        assert has_recorded_authorization(
            {"privacy_authorization_at": "2026-12-28T00:00:00+00:00"}
        )


class TestFormConsentEnforcement:
    @pytest.fixture
    def app_growth(self, monkeypatch, tmp_path):
        monkeypatch.setattr(cfg, "DATAROOM_GROWTH_DESK_ENABLED", True)
        monkeypatch.setattr(cfg, "privacy_authorization_required", lambda: True)
        monkeypatch.delenv("APPLICATION_ROOT", raising=False)
        sa = tmp_path / "sa.json"
        sa.write_text("{}", encoding="utf-8")
        monkeypatch.setattr(cfg, "APPLICATION_ROOT", "")
        monkeypatch.setattr(cfg, "MAX_UPLOAD_BYTES", 50 * 1024 * 1024)
        monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")
        monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "test-key")
        monkeypatch.setattr(cfg, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))
        monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "callback-token")

        with (
            patch("app.main.Redis") as redis_cls,
            patch("app.main.Queue") as queue_cls,
        ):
            conn = MagicMock()
            conn.ping.return_value = True
            redis_cls.from_url.return_value = conn
            queue = MagicMock()
            queue_cls.return_value = queue
            from app.main import create_app

            app = create_app()
            yield app, queue

    def test_rejects_submit_without_privacy_checkbox(self, app_growth):
        app, queue = app_growth
        res = app.test_client().post(
            "/scan",
            data={
                "company_name": "Synthetic Co",
                "full_name": "Test User",
                "email": "test@synthetic.test",
                "phone": "+57 300 123 4567",
                "source_mode": "drive",
                "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
            },
        )
        assert res.status_code == 200
        assert "privacidad" in res.text.lower() or "privacy" in res.text.lower()
        queue.enqueue.assert_not_called()

    def test_accepts_with_privacy_checkbox(self, app_growth):
        app, queue = app_growth
        job = MagicMock()
        job.id = "consent-job-1"
        queue.enqueue.return_value = job
        with (
            patch("app.notify.notify_submission"),
            patch("app.growth_desk.on_submission_enqueued"),
            patch("scanner.drive_access_guard.assert_drive_not_publicly_shared"),
        ):
            res = app.test_client().post(
                "/scan",
                data={
                    "company_name": "Synthetic Co",
                    "full_name": "Test User",
                    "email": "test@synthetic.test",
                    "phone": "+57 300 123 4567",
                    "source_mode": "drive",
                    "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
                    "privacy_consent": "1",
                },
                follow_redirects=False,
            )
        assert res.status_code == 302

    def test_authorization_record_save_failure_does_not_enqueue(self, app_growth):
        app, queue = app_growth
        with (
            patch(
                "app.privacy_authorization_store.persist_authorization_record",
                side_effect=RuntimeError("redis unavailable"),
            ),
            patch("app.notify.notify_submission") as notify,
            patch("app.growth_desk.on_submission_enqueued") as growth_hook,
            patch("scanner.drive_access_guard.assert_drive_not_publicly_shared"),
        ):
            res = app.test_client().post(
                "/scan",
                data={
                    "company_name": "Synthetic Co",
                    "full_name": "Test User",
                    "email": "test@synthetic.test",
                    "phone": "+57 300 123 4567",
                    "source_mode": "drive",
                    "drive_url": "https://drive.google.com/drive/folders/abcdefghij",
                    "privacy_consent": "1",
                },
                follow_redirects=False,
            )
        assert res.status_code == 200
        assert "autorización" in res.text.lower() or "authorization" in res.text.lower()
        queue.enqueue.assert_not_called()
        notify.assert_not_called()
        growth_hook.assert_not_called()


def test_sweep_growth_desk_retries_disabled(monkeypatch):
    monkeypatch.setattr(cfg, "DATAROOM_GROWTH_DESK_ENABLED", False)
    assert sweep_growth_desk_retries() == 0