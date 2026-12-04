#!/usr/bin/env python3
"""Capture branded UI screenshots (dev server on 127.0.0.1:18080)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "docs" / "screenshots"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["APPLICATION_ROOT"] = "/dataroom"
    env["PORT"] = "18080"
    env["REDIS_URL"] = "redis://127.0.0.1:9/0"
    env["DATAROOM_AI_MODE"] = "agent"
    env["DATAROOM_AGENT_WEBHOOK_URL"] = "https://example.test/hook"
    env["DATAROOM_AGENT_WEBHOOK_SECRET"] = "x"
    env["DATAROOM_CALLBACK_TOKEN"] = "y"

    proc = subprocess.Popen(
        [sys.executable, "-m", "app.main"],
        cwd=REPO,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(1.5)
        base = "http://127.0.0.1:18080/dataroom"
        with sync_playwright() as p:
            launch_kw: dict = {"headless": True}
            chrome = Path("/opt/google/chrome/chrome")
            if chrome.is_file():
                launch_kw["executable_path"] = str(chrome)
            browser = p.chromium.launch(**launch_kw)
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(f"{base}/", wait_until="networkidle")
            page.screenshot(
                path=str(OUT / "dataroom-live-after.png"), full_page=True
            )
            page.goto(
                f"{base}/status/demo-job-id", wait_until="networkidle"
            )
            page.screenshot(
                path=str(OUT / "dataroom-status-live-after.png"), full_page=True
            )
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    print("wrote", OUT / "dataroom-live-after.png")
    print("wrote", OUT / "dataroom-status-live-after.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())