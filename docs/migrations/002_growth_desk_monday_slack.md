# Migration 002 — Growth desk (Monday + Slack) and Ley 1581 consent

**Applies to:** deployments enabling `DATAROOM_GROWTH_DESK_ENABLED`.

## Data store

RQ job metadata only:

| Field | Location | Notes |
|-------|----------|--------|
| `privacy_authorization_at` | `job.meta["submission"]` | ISO timestamp when founder accepted the privacy notice |
| `privacy_notice_version` | `job.meta["submission"]` | Version string, default `2026-12-28` |
| `marketing_consent` | `job.meta["submission"]` | Optional marketing opt-in |
| `growth_desk` | `job.meta` | Monday item id, Slack flags, retry state |

No SQL migration. Redis sorted set `cth:growth_desk:retries` (override with `GROWTH_DESK_RETRY_QUEUE_KEY`) holds failed sync retries.

## Feature flag (default off)

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATAROOM_GROWTH_DESK_ENABLED` | `false` | Master switch: Monday + Slack logging only |
| `DATAROOM_PRIVACY_AUTHORIZATION_REQUIRED` | production | Ley 1581 authorization (separate from logging; see below) |
| `DATAROOM_PRIVACY_NOTICE_VERSION` | `2026-12-28` | Stored on each authorized submission |
| `DATAROOM_PRIVACY_NOTICE_URL` | CTH privacy URL | Linked from consent checkboxes (EN/ES) |

When logging is **off**, Monday/Slack are inactive. Privacy authorization follows `DATAROOM_PRIVACY_AUTHORIZATION_REQUIRED` (on in production when a notice URL is configured).

## Monday.com (configure before enabling in production)

| Variable | Default | Purpose |
|----------|---------|---------|
| `MONDAY_API_TOKEN` | *(empty)* | API token with write access to the target board |
| `MONDAY_BOARD_ID` | `18442591481` | Growth pipeline board |
| `MONDAY_COL_*` | `*_mkplaceholder_*` | **Replace** with real column IDs from your board |

Source app column value is always **`DataroomScanner`** (exact spelling).

Monday receives: company name, email, verdict, fit GO, consent basis, restricted ops link (`/status/<job_id>` on `DATAROOM_OPS_BASE_URL`), submission UUID. It does **not** receive report tokens, OTP codes, or public report deep links.

**Operator checklist before activation:** confirm the Monday board is **private** to CTH staff, column IDs match production, and test with a synthetic submission in staging.

## Slack (private internal channel)

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATAROOM_GROWTH_SLACK_WEBHOOK_URL` | *(empty)* | Incoming webhook for the internal alerts channel |

Messages contain only app name, opaque submission ref (`DS-xxxxxxxx`), and status — no names, emails, companies, tokens, or document content.

## Ops base URL

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATAROOM_OPS_BASE_URL` | `DATAROOM_PUBLIC_BASE_URL` + `APPLICATION_ROOT` | Restricted link target for Monday |

## Failure handling

- Sync errors **do not** block intake or scans.
- Retries are queued with backoff (`GROWTH_DESK_MAX_RETRY_ATTEMPTS`, default 5).
- One failure email per job to `GROWTH_DESK_FAILURE_NOTIFY_EMAIL` (default `gideon.blaauw@cleantechhub.net`).

Schedule `app.tasks.sweep_growth_desk_retry_jobs` on the worker (same cadence as agent timeout sweep).

## Deploy order

1. Deploy web + worker with flag **off**; verify existing flows.
2. Configure Monday column IDs and Slack webhook in secrets (not git).
3. Verify Monday board privacy and permissions.
4. Set `DATAROOM_GROWTH_DESK_ENABLED=true` on web and worker together.
5. Submit a **synthetic** test job; confirm Monday item and Slack alert.
6. Complete scan + CTH release; confirm verdict updates on the same Monday item (**Fit GO** is set manually after a human call — not by the scanner).