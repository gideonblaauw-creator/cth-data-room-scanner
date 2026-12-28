"""Playwright: report email verify + CTH release through rendered HTML forms."""

from __future__ import annotations

import socket
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")

JOB_ID = "job-browser-flow"
FOUNDER_EMAIL = "founder@example.com"
CTH_TOKEN = "cth-reviewer-token"
OTP_CODE = "424242"


@pytest.fixture(autouse=True)
def _secured_report_auth(monkeypatch, tmp_path):
    """Override conftest defaults so the live app serves the auth panel."""
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr("scanner.config.OUTPUT_DIR", out)
    monkeypatch.setattr("scanner.config.APPLICATION_ROOT", "/dataroom")
    monkeypatch.setattr("scanner.config.DATAROOM_SERVE_REPORT_INLINE", True)
    monkeypatch.setattr("scanner.config.DATAROOM_REPORT_AUTH_DISABLED", False)
    monkeypatch.setattr(
        "scanner.config.DATAROOM_REPORT_ACCESS_SECRET",
        "playwright-report-session-secret",
    )
    monkeypatch.setattr("scanner.config.DATAROOM_REQUIRE_REPORT_RELEASE", True)
    monkeypatch.setattr("scanner.config.DATAROOM_CTH_REVIEWER_TOKEN", CTH_TOKEN)
    monkeypatch.setattr(
        "scanner.config.DATAROOM_CTH_REVIEWER_EMAILS",
        "reviewer@cleantechhub.net",
    )
    report_html = out / "co-2026-01.html"
    report_html.write_text(
        "<html><body><p>Browser report secret</p></body></html>",
        encoding="utf-8",
    )
    return {"output": out, "report_html": report_html}


@pytest.fixture
def live_report_base(_secured_report_auth):
    import os

    from fakeredis import FakeRedis

    os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
    os.environ.setdefault("DATAROOM_CALLBACK_TOKEN", "playwright-token")

    job = MagicMock()
    job.is_finished = True
    job.is_failed = False
    job.get_status.return_value = "finished"
    job.result = None
    job.exc_info = None
    job.refresh = MagicMock()
    job.meta = {
        "submission": {"email": FOUNDER_EMAIL, "company_name": "Browser Co"},
        "report_html_path": str(_secured_report_auth["report_html"]),
        "report_release_status": "pending",
    }

    fake_redis = FakeRedis()

    import scanner.config as cfg

    cfg.DATAROOM_CALLBACK_TOKEN = "playwright-token"

    with (
        patch("app.main.Redis") as redis_cls,
        patch("app.main.Queue") as queue_cls,
        patch("app.main.Job") as job_cls,
        patch("app.main.sweep_agent_timeouts"),
        patch("app.main.apply_agent_timeout_for_job"),
        patch("app.report_auth.generate_otp_code", return_value=OTP_CODE),
        patch("app.notify.notify_report_access_code"),
    ):
        redis_cls.from_url.return_value = fake_redis
        queue_cls.return_value = MagicMock()
        job_cls.fetch.return_value = job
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
        yield {"base": f"http://127.0.0.1:{port}/dataroom", "job": job}


@pytest.fixture(scope="module")
def playwright_browser():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


def _auth_forms(page):
    return page.locator("form.auth-form")


def _run_flow(playwright_browser, stack, *, ui_lang: str, mobile: bool) -> None:
    base = stack["base"]
    status_url = f"{base}/status/{JOB_ID}?ui_lang={ui_lang}"
    viewport = {"width": 390, "height": 844} if mobile else {"width": 1280, "height": 800}

    founder_ctx = playwright_browser.new_context(viewport=viewport)
    cth_ctx = playwright_browser.new_context(viewport=viewport)
    founder = founder_ctx.new_page()
    cth = cth_ctx.new_page()

    try:
        founder.goto(status_url, wait_until="networkidle")
        forms = _auth_forms(founder)
        assert forms.count() >= 2

        request_form = forms.nth(0)
        request_form.locator('input[name="email"]').fill(FOUNDER_EMAIL)
        request_form.locator('button[type="submit"]').click()
        founder.wait_for_load_state("networkidle")

        verify_form = _auth_forms(founder).nth(1)
        verify_form.locator('input[name="email"]').fill(FOUNDER_EMAIL)
        verify_form.locator('input[name="code"]').fill(OTP_CODE)
        verify_form.locator('button[type="submit"]').click()
        founder.wait_for_load_state("networkidle")

        if ui_lang == "en":
            assert founder.locator("text=under CTH review").count() > 0
            assert founder.locator("text=Open your report").count() == 0
        else:
            assert founder.locator("text=revisión de CTH").count() > 0
            assert founder.locator("text=Abrir informe").count() == 0

        report_resp = founder.request.get(f"{base}/status/{JOB_ID}/report")
        assert report_resp.status == 401

        cth.goto(status_url, wait_until="networkidle")
        cth.locator("details summary").click()
        token_form = cth.locator('form[action*="auth/cth"]')
        token_form.locator('input[name="cth_token"]').fill(CTH_TOKEN)
        token_form.locator('button[type="submit"]').click()
        cth.wait_for_load_state("networkidle")

        if ui_lang == "en":
            release_btn = cth.locator(
                "form.report-release-form button", has_text="Release report"
            )
        else:
            release_btn = cth.locator(
                "form.report-release-form button", has_text="Publicar informe"
            )
        assert release_btn.count() == 1
        release_btn.click()
        cth.wait_for_load_state("networkidle")

        assert stack["job"].meta.get("report_release_status") == "released"

        founder.goto(status_url, wait_until="networkidle")
        if ui_lang == "en":
            open_link = founder.locator("a.btn-primary", has_text="Open your report")
        else:
            open_link = founder.locator("a.btn-primary", has_text="Abrir informe")
        assert open_link.count() == 1

        with founder.expect_popup() as popup_info:
            open_link.click()
        report_page = popup_info.value
        report_page.wait_for_load_state("networkidle")
        assert "Browser report secret" in report_page.content()
    finally:
        founder_ctx.close()
        cth_ctx.close()


@pytest.mark.parametrize("ui_lang", ["en", "es"])
@pytest.mark.parametrize("mobile", [False, True])
def test_report_access_browser_flow(
    playwright_browser, live_report_base, ui_lang, mobile
):
    _run_flow(playwright_browser, live_report_base, ui_lang=ui_lang, mobile=mobile)