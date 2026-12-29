#!/usr/bin/env python3
"""
Synthetic Growth desk logging dry run (CTH-GROWTH-013).
Captures Monday/Slack payloads with HTTP stubbed — no live writes.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scanner.config as cfg
from app.growth_desk.monday import build_column_values
from app.growth_desk.sync import (
    on_review_released,
    on_scan_complete,
    on_submission_enqueued,
)
from app.privacy_consent import consent_basis_label, has_recorded_authorization

SYNTHETIC_JOB_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SYNTHETIC_SUBMISSION = {
    "company_name": "N1228 Synthetic Ventures",
    "full_name": "Dry Run Founder",
    "email": "dry-run@synthetic.cth.invalid",
    "privacy_authorization_at": "2026-12-29T02:00:00+00:00",
    "privacy_notice_version": "2026-12-28",
    "marketing_consent": False,
}


def _configure_dry_run_env() -> None:
    os.environ["DATAROOM_GROWTH_DESK_ENABLED"] = "true"
    os.environ["MONDAY_API_TOKEN"] = "dry-run-stub-token-not-live"
    os.environ["MONDAY_BOARD_ID"] = "18442591481"
    os.environ["DATAROOM_GROWTH_SLACK_WEBHOOK_URL"] = "https://hooks.slack.invalid/dry-run"
    os.environ["DATAROOM_PUBLIC_BASE_URL"] = "https://apps.synthetic.cth.invalid"
    os.environ["APPLICATION_ROOT"] = "/dataroom"
    os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/15"
    for key, val in os.environ.items():
        if key.startswith("DATAROOM_") or key.startswith("MONDAY_") or key == "APPLICATION_ROOT":
            setattr(cfg, key, val) if hasattr(cfg, key) else None
    cfg.DATAROOM_GROWTH_DESK_ENABLED = True
    cfg.MONDAY_API_TOKEN = os.environ["MONDAY_API_TOKEN"]
    cfg.MONDAY_BOARD_ID = os.environ["MONDAY_BOARD_ID"]
    cfg.DATAROOM_GROWTH_SLACK_WEBHOOK_URL = os.environ["DATAROOM_GROWTH_SLACK_WEBHOOK_URL"]
    cfg.DATAROOM_PUBLIC_BASE_URL = os.environ["DATAROOM_PUBLIC_BASE_URL"]
    cfg.APPLICATION_ROOT = os.environ["APPLICATION_ROOT"]
    cfg.REDIS_URL = os.environ["REDIS_URL"]


def _job(meta_overrides: dict | None = None) -> MagicMock:
    job = MagicMock()
    job.id = SYNTHETIC_JOB_ID
    job.meta = {"submission": dict(SYNTHETIC_SUBMISSION)}
    if meta_overrides:
        job.meta.update(meta_overrides)
    job.is_finished = False
    job.result = None
    job.save_meta = MagicMock(side_effect=lambda: None)

    def _merge_save():
        pass

    job.save_meta.side_effect = _merge_save
    return job


def main() -> int:
    _configure_dry_run_env()
    out_dir = ROOT / "nightly" / "2026-12-29" / "N1228-G21-logging-dry-run"
    out_dir.mkdir(parents=True, exist_ok=True)

    capture: dict = {
        "app": "DataroomScanner",
        "synthetic_only": True,
        "live_monday_calls": 0,
        "live_slack_calls": 0,
        "phases": {},
    }

    # Consent gate (no authorization)
    job_no_auth = _job()
    job_no_auth.meta["submission"].pop("privacy_authorization_at")
    with patch("app.growth_desk.monday._graphql") as gql, patch(
        "app.growth_desk.slack.post_growth_slack_message"
    ) as slack:
        on_submission_enqueued(job_no_auth)
        capture["consent_gate_without_authorization"] = {
            "monday_graphql_calls": gql.call_count,
            "slack_post_calls": slack.call_count,
            "growth_meta_saved": job_no_auth.save_meta.called,
        }

    monday_graphql: list[dict] = []
    slack_messages: list[str] = []

    def stub_graphql(query: str, variables: dict):
        monday_graphql.append({"query_kind": "create" if "create_item" in query else "update", "variables": variables})
        return {"create_item": {"id": "monday-dry-run-item-1"}}

    def stub_slack(**kwargs):
        slack_messages.append(kwargs.get("text", ""))

    job = _job()
    with (
        patch("app.growth_desk.monday._graphql", side_effect=stub_graphql),
        patch("app.growth_desk.slack.post_growth_slack_message", side_effect=stub_slack),
    ):
        on_submission_enqueued(job)
        on_scan_complete(job, recommendation="tier2", pending_review=True)
        job.is_finished = True
        job.result = {"recommendation": "go_phase1"}
        job.meta["growth_desk"] = job.meta.get("growth_desk") or {}
        job.meta["growth_desk"].setdefault("monday_item_id", "monday-dry-run-item-1")
        job.meta["growth_desk"]["intake_slack_sent"] = True
        job.meta["growth_desk"]["scan_slack_sent"] = True
        job.meta["growth_desk"]["phases"] = {"intake": "ok", "scan_complete": "ok"}
        on_review_released(job, recommendation="go_phase1")

    intake_cols = json.loads(monday_graphql[0]["variables"]["columnValues"])
    capture["phases"]["intake"] = {
        "monday_column_values": intake_cols,
        "slack_text": slack_messages[0] if slack_messages else None,
    }
    capture["phases"]["scan_complete"] = {
        "monday_updates": [e["variables"] for e in monday_graphql[1:] if e["query_kind"] == "update"][:1],
        "slack_text": slack_messages[1] if len(slack_messages) > 1 else None,
    }
    capture["phases"]["review_released"] = {
        "monday_updates": [e["variables"] for e in monday_graphql if e["query_kind"] == "update"][-1:],
        "slack_text": slack_messages[-1] if slack_messages else None,
    }

    # Idempotent retry
    job2 = _job(
        meta_overrides={
            "growth_desk": {
                "monday_item_id": "monday-dry-run-item-1",
                "intake_slack_sent": True,
            }
        }
    )
    slack_retry: list[str] = []
    with (
        patch("app.growth_desk.monday.update_submission_item") as upd,
        patch(
            "app.growth_desk.slack.post_growth_slack_message",
            side_effect=lambda **kw: slack_retry.append(kw.get("text", "")),
        ),
    ):
        on_submission_enqueued(job2)
    capture["idempotency_intake_retry"] = {
        "monday_update_called": upd.call_count == 1,
        "slack_posts": len(slack_retry),
    }

    # Static sample from build_column_values for spec diff
    link = f"{cfg.ops_base_url().rstrip('/')}/status/{SYNTHETIC_JOB_ID}"
    static_monday = build_column_values(
        company_name=SYNTHETIC_SUBMISSION["company_name"],
        email=SYNTHETIC_SUBMISSION["email"],
        verdict="Pending",
        fit_go="",
        consent_basis=consent_basis_label(SYNTHETIC_SUBMISSION),
        restricted_link=link,
        submission_id=SYNTHETIC_JOB_ID,
    )
    capture["reference_payload"] = {
        "has_recorded_authorization": has_recorded_authorization(SYNTHETIC_SUBMISSION),
        "monday_columns": static_monday,
        "slack_intake_template": f"[{cfg.GROWTH_DESK_SOURCE_APP}] New submission — ref DS-aaaaaaaa — status: intake",
    }

    (out_dir / "dataroom-scanner-payloads.json").write_text(
        json.dumps(capture, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_dir / "monday-intake-column-values.json").write_text(
        json.dumps(intake_cols, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out_dir / "slack-messages.json").write_text(
        json.dumps(slack_messages, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"written": str(out_dir), "monday_calls": len(monday_graphql), "slack_calls": len(slack_messages)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())