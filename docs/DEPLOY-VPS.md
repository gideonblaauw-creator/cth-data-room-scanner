# Deploy — CTH Data Room Scanner on OVH VPS

Target URL: **https://apps.cleantechhub.net/dataroom**  
Edge: **Caddy** (TLS) + **oauth2-proxy** (Google SSO) → Flask on `127.0.0.1:8095`.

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

Required for live scans:

| Variable | Notes |
|----------|--------|
| `ANTHROPIC_API_KEY` | LLM scoring |
| `GOOGLE_APPLICATION_CREDENTIALS` | Path inside container, e.g. `/secrets/google-sa.json` |
| `DRIVE_REPORTS_FOLDER_ID` | Shared reports Drive folder |
| `REDIS_URL` | `redis://redis:6379/0` in compose |
| `APPLICATION_ROOT` | `/dataroom` (must match Caddy path) |
| `PORT` | `8095` (must match Caddy `reverse_proxy` and compose bind) |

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
```

**Run model:** Docker Compose (systemd optional). To run on boot, add a unit that runs `docker compose up -d` in `/opt/cth-data-room-scanner`, or use the host’s existing compose orchestration.

Verify localhost (prefix preserved — Caddy does **not** strip `/dataroom`):

```bash
curl -sS "http://127.0.0.1:8095/dataroom/health"
```

Expect JSON with `"status":"ok"` when Redis is healthy.

## 4. Caddy

In the `apps.cleantechhub.net` server block, import the snippet from this repo:

```caddyfile
import /opt/cth-data-room-scanner/deploy/caddy/dataroom.caddy
```

Ensure the shared **`oauth2_forward_auth`** snippet matches other internal apps (oauth2-proxy on `127.0.0.1:4180`). See comments in `deploy/caddy/dataroom.caddy`.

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

### B. HTTP prefix + auth (after reload)

From a machine with a valid Google SSO session (browser):

1. Open `https://apps.cleantechhub.net/dataroom/`
2. Confirm the scan form loads and the form `action` is under `/dataroom/scan`.
3. `https://apps.cleantechhub.net/dataroom/health` → JSON OK (may still require SSO depending on Caddy routing).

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
| 401 loop | oauth2-proxy / `oauth2_forward_auth` snippet |
| Redis degraded | `docker compose logs redis`; `REDIS_URL` |