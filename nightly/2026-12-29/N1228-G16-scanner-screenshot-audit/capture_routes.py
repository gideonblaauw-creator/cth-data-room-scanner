#!/usr/bin/env python3
"""N1228-G16: capture local route screenshots (no client data)."""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))

from playwright.sync_api import sync_playwright  # noqa: E402

from app.agent import (  # noqa: E402
    AGENT_STATE_COMPLETED,
    META_AGENT_RESULT,
    META_AGENT_STATE,
)
from app.submission_gates import META_SCAN_HOLD, SCAN_HOLD_NDA  # noqa: E402


def _make_jobs(out_dir: Path) -> dict[str, MagicMock]:
    report_html = out_dir / "_fixture-report.html"
    report_html.write_text(
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<title>Synthetic audit report</title></head><body>"
        "<h1>CTH Due Diligence (synthetic fixture)</h1>"
        "<p>No client data — audit-only placeholder.</p></body></html>",
        encoding="utf-8",
    )

    status_job = MagicMock()
    status_job.is_finished = False
    status_job.is_failed = False
    status_job.result = None
    status_job.exc_info = None
    status_job.get_status.return_value = "started"
    status_job.meta = {
        META_AGENT_STATE: "awaiting",
        "submission": {
            "company_name": "Screenshot Audit Co",
            "email": "audit@example.test",
            "full_name": "Audit User",
        },
    }
    status_job.refresh = MagicMock()

    nda_job = MagicMock()
    nda_job.is_finished = False
    nda_job.is_failed = False
    nda_job.result = None
    nda_job.exc_info = None
    nda_job.get_status.return_value = "queued"
    nda_job.meta = {
        META_SCAN_HOLD: SCAN_HOLD_NDA,
        "submission": {
            "company_name": "NDA Hold Co",
            "email": "nda@example.test",
        },
    }
    nda_job.refresh = MagicMock()

    report_job = MagicMock()
    report_job.is_finished = True
    report_job.is_failed = False
    report_job.result = {
        "company_name": "Report Fixture Co",
        "overall_score": 3.2,
        "html_path": str(report_html),
    }
    report_job.exc_info = None
    report_job.get_status.return_value = "finished"
    report_job.meta = {
        META_AGENT_STATE: AGENT_STATE_COMPLETED,
        META_AGENT_RESULT: {
            "company_name": "Report Fixture Co",
            "overall_score": 3.2,
            "recommendation": "go",
        },
        "report_html_path": str(report_html),
        "submission": {"email": "report@example.test"},
        "report_release_status": "released",
    }
    report_job.refresh = MagicMock()

    return {
        "g16-status": status_job,
        "g16-nda": nda_job,
        "g16-report": report_job,
    }


def _bind_app(jobs: dict[str, MagicMock], output_dir: Path):
    import fakeredis

    fake_redis = fakeredis.FakeRedis()
    os.environ.setdefault("REDIS_URL", "redis://127.0.0.1/0")
    os.environ["APPLICATION_ROOT"] = "/dataroom"
    os.environ["DATAROOM_AI_MODE"] = "agent"
    os.environ["DATAROOM_AGENT_WEBHOOK_URL"] = "https://example.test/hook"
    os.environ["DATAROOM_AGENT_WEBHOOK_SECRET"] = "audit-secret"
    os.environ["DATAROOM_CALLBACK_TOKEN"] = "audit-callback"
    os.environ["DATAROOM_REPORT_AUTH_DISABLED"] = "1"
    os.environ["DATAROOM_REQUIRE_REPORT_RELEASE"] = "0"
    os.environ["OUTPUT_DIR"] = str(output_dir)

    import scanner.config as cfg

    cfg.OUTPUT_DIR = output_dir
    cfg.APPLICATION_ROOT = "/dataroom"
    cfg.DATAROOM_REPORT_AUTH_DISABLED = True
    cfg.DATAROOM_REQUIRE_REPORT_RELEASE = False

    def fetch(job_id, connection=None):
        if job_id in jobs:
            return jobs[job_id]
        raise Exception(f"unknown job {job_id}")

    redis_p = patch("app.main.Redis")
    queue_p = patch("app.main.Queue")
    job_p = patch("app.main.Job")
    sweep_p = patch("app.main.sweep_agent_timeouts")
    apply_p = patch("app.main.apply_agent_timeout_for_job")
    redis_cls = redis_p.start()
    queue_p.start()
    job_cls = job_p.start()
    sweep_p.start()
    apply_p.start()
    redis_cls.from_url.return_value = fake_redis
    job_cls.fetch.side_effect = fetch

    from app.main import create_app

    app = create_app()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    thread = threading.Thread(
        target=lambda: app.run(
            host="127.0.0.1", port=port, debug=False, use_reloader=False
        ),
        daemon=True,
    )
    thread.start()
    time.sleep(1.2)
    base = f"http://127.0.0.1:{port}/dataroom"
    return base, [redis_p, queue_p, job_p, sweep_p, apply_p]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    fixture_out = OUT / "_output"
    fixture_out.mkdir(exist_ok=True)
    jobs = _make_jobs(fixture_out)
    patches: list = []
    try:
        base, patches = _bind_app(jobs, fixture_out)

        launch_kw: dict = {"headless": True}
        chrome = Path("/opt/google/chrome/chrome")
        if chrome.is_file():
            launch_kw["executable_path"] = str(chrome)

        viewport = {"width": 1280, "height": 900}
        with sync_playwright() as p:
            browser = p.chromium.launch(**launch_kw)
            page = browser.new_page(viewport=viewport)

            page.goto(f"{base}/?ui_lang=en", wait_until="networkidle")
            page.screenshot(path=str(OUT / "intake.png"), full_page=True)

            page.goto(f"{base}/?ui_lang=en", wait_until="networkidle")
            page.get_by_text("Upload files", exact=True).click()
            page.wait_for_timeout(200)
            page.screenshot(path=str(OUT / "upload.png"), full_page=True)

            page.goto(f"{base}/?ui_lang=en", wait_until="networkidle")
            page.get_by_text("Google Drive link", exact=True).click()
            page.wait_for_timeout(200)
            page.screenshot(path=str(OUT / "drive-link.png"), full_page=True)

            page.goto(f"{base}/status/g16-nda?ui_lang=en", wait_until="networkidle")
            page.screenshot(path=str(OUT / "nda.png"), full_page=True)

            page.goto(f"{base}/status/g16-status?ui_lang=en", wait_until="networkidle")
            page.screenshot(path=str(OUT / "status.png"), full_page=True)

            page.goto(f"{base}/status/g16-report/report", wait_until="networkidle")
            page.screenshot(path=str(OUT / "report.png"), full_page=True)

            browser.close()
    finally:
        for p in patches:
            p.stop()

    for name in (
        "intake.png",
        "upload.png",
        "drive-link.png",
        "nda.png",
        "status.png",
        "report.png",
    ):
        path = OUT / name
        if not path.is_file() or path.stat().st_size < 1000:
            print("missing or tiny:", path, file=sys.stderr)
            return 1
        print("wrote", path, path.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())