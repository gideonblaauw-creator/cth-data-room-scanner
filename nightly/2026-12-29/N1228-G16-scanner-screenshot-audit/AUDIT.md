# N1228-G16 — Data Room Scanner route screenshot audit

| Field | Value |
|-------|-------|
| Ticket | N1228-G16 (maker) |
| Repo | `gideonblaauw-creator/cth-data-room-scanner` |
| Code ref audited | PR #20 head `cursor/growth-desk-logging-bc51` |
| Run date (UTC) | 2026-12-29 |
| Environment | Cursor cloud VM, local Flask dev server (no deploy) |
| Browser | Headless Chromium via Playwright; `executable_path` `/opt/google/chrome/chrome` [source: `capture_routes.py` launch config] |
| Base URL | `http://127.0.0.1:<ephemeral>/dataroom` with `APPLICATION_ROOT=/dataroom` [source: werkzeug access log] |
| Client data | None — synthetic job IDs and `*.example.test` emails only [source: `capture_routes.py`] |

## Method

1. Checked out `cursor/growth-desk-logging-bc51` and captured UI on that tree. [source: `git branch --show-current` at audit time on maker branch based on that ref]
2. Installed `requirements.txt`, Playwright, and `fakeredis`. [source: pip / `python3 nightly/.../capture_routes.py`]
3. Ran `nightly/2026-12-29/N1228-G16-scanner-screenshot-audit/capture_routes.py` — starts patched Flask app, seeds three mock RQ jobs (`g16-status`, `g16-nda`, `g16-report`), captures six PNGs at 1280×900. [source: script in this directory]
4. Did not hit production or VPS. [source: ticket constraints]

## Route verdicts

| Route | Screenshot | HTTP | Verdict | Notes |
|-------|------------|------|---------|-------|
| **intake** (`GET /dataroom/?ui_lang=en`) | `intake.png` | 200 | **PASS** | Full intake form, CTH header/footer, Drive tab default, confidentiality (NDA) copy visible. [source: screenshot + werkzeug log] |
| **upload** (intake, Upload files tab) | `upload.png` | 200 | **PASS** | File input and accepted-types hint shown; Drive URL field hidden. [source: screenshot] |
| **Drive link** (intake, Google Drive tab) | `drive-link.png` | 200 | **PASS** | Drive folder URL field and share instructions visible. [source: screenshot] |
| **NDA** (`GET /dataroom/status/g16-nda`) | `nda.png` | 200 | **PASS** | Badge “Awaiting signed NDA” and hold copy; masked submitter email. [source: screenshot + mock `META_SCAN_HOLD`] |
| **status** (`GET /dataroom/status/g16-status`) | `status.png` | 200 | **PASS** | Job panel, “Generating report” badge, contact lines, Refresh status link; no duplicate intake form. [source: screenshot] |
| **report** (`GET /dataroom/status/g16-report/report`) | `report.png` | 200 | **PASS** | Inline HTML report served (synthetic fixture body). [source: screenshot + HTTP 200 in log] |

**Summary:** 6/6 routes captured with PNG + PASS. [source: file sizes from capture script stdout]

## Defects (founder-facing)

| ID | Severity | Route | Finding |
|----|----------|-------|---------|
| D-1 | low | status, NDA | Share-hint callout (Drive instructions) still renders above the status card on job pages — may distract from status-only context. [source: `nda.png`, `status.png`; `app/ui.py` always passes `drive_share_hint`] |
| D-2 | low | all | `GET /favicon.ico` → 404 (cosmetic; no broken page chrome). [source: werkzeug log during capture] |

No blocking defects for local UI audit scope. [inference: defects are UX polish, not 404/500 on listed routes]

## Regenerate

```bash
cd /path/to/cth-data-room-scanner
pip install -r requirements.txt playwright fakeredis
python3 -m playwright install chromium
python3 nightly/2026-12-29/N1228-G16-scanner-screenshot-audit/capture_routes.py
```

Artifacts land in this directory (`*.png`). Fixture output under `_output/` is gitignored.