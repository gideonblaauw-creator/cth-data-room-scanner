"""Playwright: client-side form validation must block POST /scan."""

from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock, patch

import pytest

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture(scope="module")
def live_form_app():
    import os

    os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
    os.environ.setdefault("DATAROOM_CALLBACK_TOKEN", "playwright-token")
    with patch("app.main.Redis") as redis_cls, patch("app.main.Queue") as queue_cls:
        conn = MagicMock()
        conn.ping.return_value = True
        redis_cls.from_url.return_value = conn
        queue_cls.return_value = MagicMock()
        import scanner.config as cfg

        cfg.APPLICATION_ROOT = ""
        cfg.DATAROOM_CALLBACK_TOKEN = "playwright-token"
        from app.main import create_app

        app = create_app()
        port = 18881
        thread = threading.Thread(
            target=lambda: app.run(
                host="127.0.0.1", port=port, debug=False, use_reloader=False
            ),
            daemon=True,
        )
        thread.start()
        time.sleep(1.2)
        yield f"http://127.0.0.1:{port}/"


def _fill_base_fields(page, base_url: str) -> None:
    page.goto(base_url, wait_until="networkidle")
    page.fill("#company_name", "Browser Co")
    page.fill("#full_name", "Test User")
    page.fill("#email", "user@browser.test")
    page.fill(
        "#drive_url",
        "https://drive.google.com/drive/folders/abcdefghij",
    )


@pytest.fixture(scope="module")
def playwright_browser():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


def test_phone_573000000000_blocked(playwright_browser, live_form_app):
    posts: list[str] = []
    page = playwright_browser.new_page()
    def _track_post(req):
        if req.method == "POST" and req.url.endswith("/scan"):
            posts.append(req.url)

    page.on("request", _track_post)
    _fill_base_fields(page, live_form_app)
    page.fill("#phone", "573000000000")
    page.click('button[type="submit"]')
    page.wait_for_timeout(400)
    scan_posts = [u for u in posts if u.endswith("/scan")]
    assert len(scan_posts) == 0
    page.close()


def test_duplicate_source_no_post(playwright_browser, live_form_app, tmp_path_factory):
    posts: list[str] = []
    sample = tmp_path_factory.mktemp("uploads") / "deck.pdf"
    sample.write_bytes(b"%PDF-1.4")
    page = playwright_browser.new_page()
    def _track_post(req):
        if req.method == "POST" and req.url.endswith("/scan"):
            posts.append(req.url)

    page.on("request", _track_post)
    _fill_base_fields(page, live_form_app)
    page.fill("#phone", "+57 300 000 0000")
    page.set_input_files("#dataroom_files", str(sample))
    page.click('button[type="submit"]')
    page.wait_for_timeout(400)
    scan_posts = [u for u in posts if u.endswith("/scan")]
    assert len(scan_posts) == 0
    assert page.locator("#client_form_error").is_visible()
    page.close()