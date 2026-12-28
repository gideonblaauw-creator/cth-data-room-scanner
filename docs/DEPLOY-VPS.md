# Deploy — CTH Data Room Scanner on OVH VPS

Target URL: **https://apps.cleantechhub.net/dataroom** (public — no site login)  
Edge: **Caddy** (TLS) → Flask on `127.0.0.1:8095`.

This document is for operators on the VPS. The Cloud Agent does not SSH or deploy; merge the PR and follow these steps manually.

## Layout on the server

| Path | Purpose |
|------|---------|
| `/opt/cth-data-room-scanner` | Git checkout of this repo |
| `/opt/cth-data-room-scanner/.env` | Production env (from `.env.production.example`) |
| `/etc/caddy/Caddyfile` | Site config; imports `deploy/caddy/dataroom.caddy` |

## 1. Update the checkout

```bash
cd /opt/cth-data-room-scanner
git fetch origin
git checkout main
git pull origin main
```

Use the commit that includes path-prefix support and compose port **8095** (not **8080** — that port is used by another app on this host).

## 2. Configure environment

```bash
cp .env.production.example .env
# Edit .env — set values documented in README / Infisical
```

Required for all deployments:

| Variable | Notes |
|----------|--------|
| `REDIS_URL` | `redis://redis:6379/0` in compose |
| `APPLICATION_ROOT` | `/dataroom` (must match Caddy path) |
| `PORT` | `8095` (must match Caddy `reverse_proxy` and compose bind) |
| `MAX_UPLOAD_BYTES` | Optional; default `52428800` (50 MB multipart form limit) |
| `MAX_UPLOAD_FILE_BYTES` | Optional; default `26214400` (25 MB per uploaded file) |
| `UPLOAD_DATA_DIR` | Optional; default `{OUTPUT_DIR}/uploads` — **mount on web + worker** |
| `UPLOAD_SIGNING_SECRET` | Optional; HMAC for agent file downloads (defaults to `DATAROOM_CALLBACK_TOKEN`) |
| `DATAROOM_ENV` | `production` (pinned in `compose.yml` for web + worker) |
| `DATAROOM_SERVE_REPORT_INLINE` | Optional; default `true` — serve HTML at `/status/<job_id>/report` |
| `DATAROOM_REPORT_ACCESS_SECRET` | **Required** with inline reports — Flask session + OTP HMAC |
| `DATAROOM_CTH_REVIEWER_TOKEN` | **Required** (or `DATAROOM_CTH_REVIEWER_EMAILS`) — CTH release + review auth |
| `DATAROOM_CTH_REVIEWER_EMAILS` | Comma-separated CTH reviewer inboxes for OTP login |
| `DATAROOM_REQUIRE_REPORT_RELEASE` | Optional; default `true` — founders see reports only after CTH release |
| `DATAROOM_OTP_TTL_SECONDS` | Optional; default `900` — one-time code lifetime |
| `DATAROOM_OTP_RESEND_COOLDOWN_SECONDS` | Optional; default `60` |
| `DATAROOM_OTP_MAX_VERIFY_ATTEMPTS` | Optional; default `5` failed guesses per code |
| `DATAROOM_OTP_JOB_MAX_FAILED_ATTEMPTS` | Optional; default `25` failed guesses per job per hour |
| `DATAROOM_OTP_JOB_FAIL_WINDOW_SECONDS` | Optional; default `3600` |
| `DATAROOM_SESSION_TTL_SECONDS` | Optional; default `86400` — verified session lifetime |

### Privacy, NDA, and Drive access (before accepting founder traffic)

| Variable | Notes |
|----------|--------|
| `DATAROOM_PRIVACY_NOTICE_URL` | **Required in production** with Ley 1581 authorization — completed EN/ES notices (legal owns copy) |
| `DATAROOM_PRIVACY_AUTHORIZATION_REQUIRED` | Defaults to on when `DATAROOM_ENV=production` |
| `DATAROOM_NDA_GATE_ENABLED` | Defaults to on in production — scans start after CTH `POST /api/internal/review/<id>/confirm-nda` or browser confirm |
| `DATAROOM_SHARE_WITH_FOUNDER` | Default `false` — when `true`, founder Drive **reader** is granted on **report release**, not at scan time |
| `UPLOAD_URL_TTL_SECONDS` | Default ≈ agent scan timeout (not 7 days) |
| `DATAROOM_SHARE_WITH_EMAIL` | Google account that reads founder Drive folders in agent mode (show on the form) |

Drive submissions are rejected when the folder tree has **anyone** or **domain-wide** permissions (web + worker + agent callback `drive_access_verified: true`). Outbound agent webhooks document this requirement.

**Retention / deletion** periods are pending — operators delete uploads and reports manually until legal publishes schedules; do not configure automatic deletion yet.

Do **not** set `DATAROOM_REPORT_AUTH_DISABLED` in production (startup rejects it). Missing `DATAROOM_REPORT_ACCESS_SECRET` denies report access instead of exposing released HTML.

### In-process mode (`DATAROOM_AI_MODE=inprocess`, default)

| Variable | Notes |
|----------|--------|
| `ANTHROPIC_API_KEY` | LLM scoring on the worker |
| `GOOGLE_APPLICATION_CREDENTIALS` | Path inside container, e.g. `/secrets/google-sa.json` |
| `DRIVE_REPORTS_FOLDER_ID` | Shared reports Drive folder |

### Agent mode (`DATAROOM_AI_MODE=agent`)

No `ANTHROPIC_API_KEY` on the VPS worker. The worker POSTs each submission to a Cursor/Grok agent webhook; the agent crawls Drive, scores, uploads the report, and POSTs results back.

**Before enabling agent mode in production:** run a controlled test with a non-production Drive folder and confirm the workbench performs the Drive sharing check **before** reading documents, and that a completed callback without `drive_access_verified: true` is rejected. The inbound API enforces the flag; Legal requires evidence the workbench checks first, not only after crawl.

`GOOGLE_APPLICATION_CREDENTIALS` is still required on the worker (read-only Drive scope is enough) so the callback path can grant **reader** on the returned `report_url` to the founder contact and `DATAROOM_SHARE_WITH_EMAIL` via `permissions.create` (`sendNotificationEmail=false`).

| Variable | Notes |
|----------|--------|
| `DATAROOM_AGENT_WEBHOOK_URL` | Receiving automation webhook URL |
| `DATAROOM_AGENT_WEBHOOK_SECRET` | Bearer token sent on outbound webhook POST |
| `DATAROOM_CALLBACK_TOKEN` | Bearer token required on inbound `POST …/api/internal/result/<submission_id>` |
| `DATAROOM_AGENT_TIMEOUT_MINUTES` | Optional; default `120` — fail job if no callback |
| `DATAROOM_PUBLIC_BASE_URL` | Optional; default `https://apps.cleantechhub.net` (used to build callback URLs) |
| `DATAROOM_SHARE_WITH_EMAIL` | Optional; CTH operator inbox — also receives **reader** on the generated report via Drive API (no notification email) |
| `DATAROOM_SHARE_WITH_FOUNDER` | Optional; default `false` — when `true`, grant **reader** on the Drive copy of the report to the submitter email **when CTH releases** the report (`sendNotificationEmail=false`) |
| `DATAROOM_SERVE_REPORT_INLINE` | Optional; default `true` — status page **Open your report** serves HTML at `/status/<job_id>/report` (opaque job id) instead of linking straight to Drive/Docs |

By default reports stay private on Drive; founders read the rendered HTML on the status URL. Optional Drive sharing does not make files public — only adds reader for named emails. After agent callback or in-process upload, partial share failures are logged and surfaced as a short note on the status page without failing the job.

**Outbound webhook** (`POST` to `DATAROOM_AGENT_WEBHOOK_URL`, header `Authorization: Bearer <DATAROOM_AGENT_WEBHOOK_SECRET>`, JSON body):

```json
{
  "submission_id": "<rq job uuid>",
  "company": "<company name>",
  "full_name": "<required>",
  "email": "<required>",
  "phone": "<required>",
  "contact": "<legacy combined string>",
  "source": "drive | upload",
  "drive_url": "<Drive folder URL or empty when upload>",
  "uploaded_files": [
    {
      "name": "deck.pdf",
      "url": "https://apps.cleantechhub.net/dataroom/api/internal/uploads/<job_id>/deck.pdf?exp=...&sig=...",
      "mime_type": "application/pdf",
      "size_bytes": 12345
    }
  ],
  "callback_url": "https://apps.cleantechhub.net/dataroom/api/internal/result/<submission_id>",
  "lang": "es | en",
  "context_notes": "<optional founder context>",
  "requirements": {
    "drive_access_check": {
      "description_en": "…",
      "callback_field": "drive_access_verified"
    }
  }
}
```

Inbound completed callbacks for Drive jobs must include `"drive_access_verified": true` after the workbench confirms the folder is not public or domain-wide.

Signed upload URLs use HMAC-SHA256 over `job_id`, filename, and `exp` (see `docs/RUNBOOK.md`).

Example receiving webhook (not secret): `https://api2.cursor.sh/automations/webhook/41742e27-ff3d-59bb-9270-9521c3ae967e`

**Inbound callback** (`POST` to `callback_url`, header `Authorization: Bearer <DATAROOM_CALLBACK_TOKEN>`, max body 1 MB):

```json
{
  "submission_id": "<same uuid>",
  "status": "completed",
  "report_url": "https://drive.google.com/drive/folders/...",
  "drive_access_verified": true,
  "result": { }
}
```

`result` must match `SCORING_OUTPUT_SCHEMA` in `scanner/score.py` (8 pillars, `company`, `overall`, etc.). On `status: "failed"`, include `"error": "human-readable reason"` (no `result` required). Repeat callbacks for an already-finished job return HTTP 200 without duplicate notifications.

The worker returns immediately after a successful webhook (job `agent_state=awaiting_agent` in RQ meta). Timeouts are enforced without blocking workers: the **RQ worker** runs `sweep_agent_timeouts` every `DATAROOM_AGENT_SWEEP_INTERVAL_SECONDS` (default **300**). The status page and callback also sweep as a backstop; optionally enqueue `app.tasks.sweep_agent_timeout_jobs` on cron as well.

**Confidential reports (inline HTML):** set `DATAROOM_REPORT_ACCESS_SECRET`, `DATAROOM_REQUIRE_REPORT_RELEASE=true`, and `DATAROOM_CTH_REVIEWER_TOKEN` and/or `DATAROOM_CTH_REVIEWER_EMAILS`. Founders verify the submitter email via one-time code before opening `/status/<id>/report`. CTH reviewers authenticate separately and release reports with `POST /api/internal/review/<id>/release` (`Authorization: Bearer <DATAROOM_CTH_REVIEWER_TOKEN>`). Production startup fails closed if inline serving is enabled without these secrets.

**Google service account (in-process mode only):**

1. Create or reuse a Google Cloud service account with **Drive API** enabled.
2. Download the JSON key; store only on the VPS (e.g. `secrets/google-sa.json`).
3. Set `GOOGLE_APPLICATION_CREDENTIALS=/secrets/google-sa.json` in `.env` (same path as the compose volume mount).
4. Share each client data-room folder and the **reports output** folder (`DRIVE_REPORTS_FOLDER_ID`) with the service account email (`client_email` in the JSON).

Submission notifications (plain SMTP — every new form submit and job success/failure emails **gideon.blaauw@cleantechhub.net** by default):

| Variable | Notes |
|----------|--------|
| `NOTIFY_EMAIL` | Recipient (default `gideon.blaauw@cleantechhub.net`) |
| `SMTP_HOST` | Outbound SMTP host |
| `SMTP_PORT` | Usually `587` (STARTTLS) or `465` |
| `SMTP_USER` | Optional — SMTP auth username (omit for open relay on private network) |
| `SMTP_PASSWORD` | Optional — SMTP auth password |
| `SMTP_FROM` | Optional From header |
| `SMTP_STARTTLS` | `true` / `false` (default `true`) |

If SMTP is unset, the app logs a warning and continues (scans are not blocked).

Mount the Google service account JSON (never commit):

```bash
mkdir -p secrets
# copy SA key to secrets/google-sa.json — path must match compose volume
```

## 3. Start / restart Compose

```bash
cd /opt/cth-data-room-scanner
docker compose pull   # if using prebuilt images later
docker compose up -d --build
docker compose ps
./scripts/record_deployed_commit.sh
```

`DEPLOYED_COMMIT` in the repo root records the git revision that last passed the steps above. It is a file on the server only (listed in `.gitignore`) — not committed to GitHub.

### Reconcile deployment records (read-only safe)

When operators suspect drift between running containers and documentation:

```bash
cd /opt/cth-data-room-scanner
echo "git HEAD:     $(git rev-parse HEAD)"
echo "DEPLOYED_COMMIT: $(cat DEPLOYED_COMMIT 2>/dev/null || echo '(missing)')"
docker compose ps
```

After a **verified** deploy (health check + smoke tests pass), update the record:

```bash
./scripts/record_deployed_commit.sh
```

Do not rewrite `DEPLOYED_COMMIT` until compose is up and `/dataroom/health` is OK. Mismatch alone is not a reason to roll back; reconcile intentionally.

Web and worker must reach Redis on the Compose network (`redis:6379`). If `/dataroom/health` shows `"redis": false`, verify from inside the web container:

```bash
docker compose exec web python -c "import redis; print(redis.from_url('redis://redis:6379/0').ping())"
```

Expect `True`. If this times out, fix Docker networking/firewall before debugging the app.

**Run model:** Docker Compose (systemd optional). To run on boot, add a unit that runs `docker compose up -d` in `/opt/cth-data-room-scanner`, or use the host’s existing compose orchestration.

Verify localhost (prefix preserved — Caddy does **not** strip `/dataroom`):

```bash
curl -sS "http://127.0.0.1:8095/dataroom/health"
```

Expect JSON with `"status":"ok"` when Redis is healthy.

## 4. Caddy

Import the snippet **before** any site-wide Basic auth on `apps.cleantechhub.net` so `/dataroom` stays public:

```caddyfile
apps.cleantechhub.net {
    import /opt/cth-data-room-scanner/deploy/caddy/dataroom.caddy
    # ... basicauth / other handlers for remaining paths ...
}
```

See ordering notes in `deploy/caddy/dataroom.caddy`.

```bash
caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

## 5. Smoke tests

### A. Fixture scan (no live client data room)

On the VPS or any machine with the repo:

```bash
cd /opt/cth-data-room-scanner
pip install -r requirements.txt   # or use a venv
pytest tests/test_hitl_demo.py -v -k fixture
```

Uses only `fixtures/sample-dataroom/` — no Drive crawl, no API keys.

### B. HTTP prefix (after reload)

No browser login required for `/dataroom`:

1. Open `https://apps.cleantechhub.net/dataroom/`
2. Confirm the scan form loads and the form `action` is under `/dataroom/scan`.
3. `curl -sS https://apps.cleantechhub.net/dataroom/health` → JSON OK (no `401` from Caddy).

Automated prefix tests (no network):

```bash
pytest tests/test_app_prefix.py -v
```

### C. Full stack script

```bash
./scripts/smoke_deploy.sh
```

## 6. Submitting a real scan

Only after fixture and health checks pass. Use a **test** Drive folder shared with the service account, not a production client dataroom, until operators sign off.

## Troubleshooting

| Symptom | Check |
|---------|--------|
| 502 on `/dataroom` | `docker compose logs web`; port 8095 listening on 127.0.0.1 |
| Static assets / links go to `/scan` not `/dataroom/scan` | `APPLICATION_ROOT=/dataroom` in `.env`; restart `web` |
| 401 on `/dataroom` | Move dataroom `import` above site-wide `basicauth` in Caddy |
| Redis degraded | `docker compose logs redis`; `REDIS_URL` |