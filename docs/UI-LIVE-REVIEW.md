# Live UI review (apps.cleantechhub.net/dataroom)

Playwright click-through on production **before** this PR’s deploy, plus fixes in PR #16.

## Broken / misleading controls (live, pre-deploy)

| Control | Symptom | Root cause |
|---------|---------|------------|
| **Report access on status page** | Looked like “button not working” — only a `<pre>` text block; Drive URL not clickable | Legacy template rendered `summary` verbatim (no `report_url` link). **Fix:** `Open your report` primary button from `job.meta.report_url` / agent result; hide local `output/` paths. |
| **“Iniciar escaneo” on status page** | Second full form on status page confused founders (risk of double submit) | Form always shown. **Fix:** hide scan form when `job_id` is present; show **← Nuevo escaneo** link instead. |
| **Language select** | Appeared broken (always showed Español after POST) | Template hard-coded `selected` on `es`. **Fix:** preserve `lang` on validation re-render. |
| **Unknown status URL** | HTTP 200 for invalid job IDs | **Fix:** return **404** with friendly message. |

## Verified working on live (no code change required)

| Control | Result |
|---------|--------|
| Form `action` | `POST /dataroom/scan` (not bare `/scan`) |
| Empty submit | HTML5 validation; no request |
| **Actualizar estado** | Reloads same `/dataroom/status/<id>` |
| Console | No JS errors (server-rendered app) |

## Routing hardening (misconfiguration)

If `APPLICATION_ROOT` is unset on the worker but Caddy sends `X-Forwarded-Prefix: /dataroom`, routes could 404 and buttons would “do nothing”. **`ScriptNameMiddleware`** now falls back to `X-Forwarded-Prefix` when env prefix is empty (`tests/test_wsgi_prefix.py`).

## Brand refresh

CleantechHUB palette in `app/ui.py`: Deep Blue `#0C498A`, Light Cyan `#B2EEFA`, accents `#9DC384` / `#669348` / `#69B5FA`; Open Sans + PT Sans; header **CleantechHUB · Data Room Scanner**; footer tagline **Inspira. Actúa. Transforma.**

## Screenshots

| | Before (live) | After (local branded build) |
|--|---------------|-----------------------------|
| Form | `docs/screenshots/dataroom-live-before.png` | `docs/screenshots/dataroom-live-after.png` |
| Status | `docs/screenshots/dataroom-status-live-before.png` | `docs/screenshots/dataroom-status-live-after.png` |

Regenerate after shots: `python3 scripts/capture_ui_screenshots.py` (requires Playwright Chromium).