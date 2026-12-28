# CTH Data Room Scanner — Operator runbook

Production: **https://apps.cleantechhub.net/dataroom** · Compose on OVH VPS · path prefix `/dataroom`.

## Schema migration (contact fields + uploads)

There is no SQL database. Submissions live in **RQ job metadata** (`job.meta["submission"]`).

| Field | Introduced | Notes |
|-------|------------|--------|
| `full_name`, `email`, `phone` | 2026-12 | `phone` optional; name and email required |
| `privacy_authorization_at`, `nda_confirmed_at` | 2026-12 | Legal gates (production) |
| Redis `cth:privacy_authorization:{job_id}` | 2026-12 | Ley 1581 proof (no TTL; survives RQ `result_ttl`) |
| `contact` | legacy | Combined string; still sent on webhooks for older automations |
| `source_mode` | 2026-12 | `drive` or `upload` |
| `uploaded_files` | 2026-12 | Agent mode: signed URLs in webhook payload |
| `upload_folder_id` | 2026-12 | `upload:{job_id}` when files were uploaded |

**Migration step:** deploy the new web + worker images together. No backfill required. Old jobs keep their existing `meta`; new submits always populate the new fields.

## Environment variables (new / changed)

| Variable | Default | Purpose |
|----------|---------|---------|
| `MAX_UPLOAD_BYTES` | `52428800` | Flask `MAX_CONTENT_LENGTH` — **on the VPS, change legacy `.env` value `1048576` → `52428800` before enabling file uploads** |
| `MAX_UPLOAD_FILE_BYTES` | `26214400` | Per-file validation |
| `UPLOAD_DATA_DIR` | `{OUTPUT_DIR}/uploads` | On-disk storage per job |
| `UPLOAD_URL_TTL_SECONDS` | `7200` (≈ agent timeout) | Signed URL lifetime for agent downloads |
| `UPLOAD_SIGNING_SECRET` | *(falls back to `DATAROOM_CALLBACK_TOKEN`)* | HMAC for `/api/internal/uploads/...` |
| `DATAROOM_PRIVACY_AUTHORIZATION_REQUIRED` | on in production | Ley 1581 checkbox + API validation |
| `DATAROOM_NDA_GATE_ENABLED` | on in production | Hold scans until `POST …/confirm-nda` |
| `DATAROOM_GROWTH_DESK_ENABLED` | `false` | Monday + Slack logging only (`docs/migrations/002_growth_desk_monday_slack.md`) |

The worker runs Growth desk retry sweeps on the same interval as agent timeout sweeps when logging is enabled.

## Data retention and deletion (draft — Legal review)

**Status:** All calendar retention periods remain **`[PENDIENTE — Gideon D-060-RET]`** until the Legal desk publishes decision **D-060-RET** and linked **D-060-*** schedules. Do not enable automated pruning, Redis TTL on authorization keys, or cron deletion jobs until then.

**Operator rule until sign-off:** delete data manually only when Legal or Growth Ops instruct a specific job or cohort. The application does **not** expire Ley 1581 authorization records automatically (`app/privacy_authorization_store.py`).

Cross-check: open PR #20 (`cursor/growth-desk-logging-bc51`) for Growth desk fields; PR #13 contained no separate compliance-notice artifact for retention (SMTP and form hardening only).

### Privacy notice placeholders → Legal decisions (D-060)

These deploy-time and intake fields must match the published EN/ES notices Legal owns. Replace placeholders after the corresponding decision is recorded.

| Placeholder / config | Stored on | Legal decision |
|----------------------|-----------|----------------|
| `DATAROOM_PRIVACY_NOTICE_URL` | env (links from consent UI) | **D-060-NOTICE-URL** — canonical public notice URL |
| `DATAROOM_PRIVACY_NOTICE_VERSION` | env default + `job.meta["submission"].privacy_notice_version` + Redis auth record | **D-060-NOTICE-VER** — version string shown to founders |
| Form copy: Ley 1581 authorization checkbox (EN/ES) | UI only | **D-060-NOTICE-TEXT-AUTH** |
| Form copy: optional marketing checkbox (EN/ES) | UI only | **D-060-NOTICE-TEXT-MKT** |
| Form copy: mutual NDA warning (`nda-notice` block) | UI only | **D-060-NOTICE-TEXT-NDA** |
| `consent_basis` string for Monday (`app/privacy_consent.py`) | Growth desk column when enabled | **D-060-NOTICE-CONSENT-LABEL** |

### Retention inventory (periods pending D-060-RET)

| Data category | Location | What is kept | Retention period | Decision | Notes |
|---------------|----------|--------------|------------------|----------|-------|
| **Uploaded files** | `UPLOAD_DATA_DIR/{job_id}/` on VPS volume | Founder-uploaded decks/docs for agent download | `[PENDIENTE — Gideon D-060-RET]` | **D-060-UPLOAD** | Signed URLs expire per `UPLOAD_URL_TTL_SECONDS`; **files remain on disk** until manual prune |
| **Scan reports (VPS)** | `OUTPUT_DIR` — HTML/PDF per job | Generated report artifacts served at `/status/<job_id>/report` when released | `[PENDIENTE — Gideon D-060-RET]` | **D-060-REPORT-VPS** | RQ `result_ttl` (86400s) expires job **results**, not necessarily all files under `OUTPUT_DIR` |
| **Scan reports (Drive copy)** | Google Drive — `DRIVE_REPORTS_FOLDER_ID` and per-job `report_url` | CTH-owned report files and optional `reader` grants | `[PENDIENTE — Gideon D-060-RET]` | **D-060-REPORT-DRIVE** | Revoke sharing via Drive; deletion follows Google Workspace policy |
| **Founder Drive source** | Submitter’s Drive folder | Read-only crawl in Drive/agent mode; not copied to VPS by default | `[PENDIENTE — Gideon D-060-RET]` | **D-060-DRIVE-SOURCE** | Founder retains ownership; CTH access is via SA share |
| **Agent workbench copies** | External agent / Cursor workbench environment | Temporary copies while crawling Drive or downloading signed upload URLs | `[PENDIENTE — Gideon D-060-RET]` | **D-060-WORKBENCH** | Purge per workbench vendor retention; Legal defines evidence for `drive_access_verified` checks |
| **Authorization records (Ley 1581)** | Redis `cth:privacy_authorization:{job_id}` **and** mirror fields on `job.meta["submission"]` | `privacy_authorization_at`, `privacy_notice_version`, `marketing_consent`, `company_name`, `email` | `[PENDIENTE — Gideon D-060-RET]` — **minimum: keep until D-060-AUTH says otherwise** | **D-060-AUTH** | **Proof of authorization** — do not delete until Legal sets a floor; no Redis TTL in app |
| **RQ submission metadata** | Redis RQ job `meta["submission"]` | Contact fields, gates, growth_desk ids, NDA timestamps | `[PENDIENTE — Gideon D-060-RET]` | **D-060-JOB-META** | Tied to job lifecycle; may outlive `result_ttl` in meta |
| **Failed / abandoned NDA holds** | Same as job meta + optional uploads + Redis auth | Submissions with `scan_hold=nda_pending` / status `awaiting_nda` never confirmed via `confirm-nda` | `[PENDIENTE — Gideon D-060-RET]` | **D-060-NDA-HOLD** | May include PII and uploaded files **without** a completed scan — treat as sensitive; Legal defines when to purge |
| **SMTP notification bodies** | Operator mailboxes / logs | Full PII in intake and completion emails when SMTP configured | `[PENDIENTE — Gideon D-060-RET]` | **D-060-NOTIFY** | Outside app storage |
| **Growth desk (Monday / Slack)** | Monday board `MONDAY_BOARD_ID` when `DATAROOM_GROWTH_DESK_ENABLED` | Company, email, verdict, ops link — no report tokens | `[PENDIENTE — Gideon D-060-RET]` | **D-060-GROWTH-DESK** | Monday/Slack vendor retention applies |

### Authorization records — proof requirement

Ley 1581 authorization must remain demonstrable after the scan job result expires:

1. **Redis** keys `cth:privacy_authorization:{job_id}` are written at intake with **no expiry** (`persist_authorization_record`).
2. **Do not** `DEL` those keys or bulk-flush Redis for “cleanup” unless Legal documents destruction under **D-060-AUTH** and **D-060-RET**.
3. Export for audits: `GET cth:privacy_authorization:<job_id>` or use `load_authorization_record` in a one-off admin script.

### Manual deletion checklist (operators)

Until automated schedules exist:

1. Identify `job_id` (and Monday item if Growth desk enabled).
2. Confirm Legal/Growth approval for that cohort.
3. Delete VPS paths: `UPLOAD_DATA_DIR/{job_id}/` and report files under `OUTPUT_DIR` for that job.
4. Remove or archive Drive report copies and revoke `reader` ACLs if granted.
5. Confirm workbench/agent vendor has purged temporary copies (**D-060-WORKBENCH**).
6. Delete Redis `cth:privacy_authorization:{job_id}` **only** if **D-060-AUTH** allows destruction for that case.
7. Archive or delete Monday item per Growth desk policy.

### When D-060-RET is published

Replace every `[PENDIENTE — Gideon D-060-RET]` in this section with the approved durations, update the decision table links, and only then add automated jobs or TTLs in application code.

Ensure `web` and `worker` share the same volume mount for `OUTPUT_DIR` / `UPLOAD_DATA_DIR`.

## Backend verification checklist (after deploy)

1. **Upload directory** — inside the worker container:
   ```bash
   docker compose exec worker python -c "
   from scanner.config import UPLOAD_DATA_DIR
   import os
   UPLOAD_DATA_DIR.mkdir(parents=True, exist_ok=True)
   t = UPLOAD_DATA_DIR / '.write-test'
   t.write_text('ok'); t.unlink()
   print('writable', UPLOAD_DATA_DIR)
   "
   ```
2. **Form fields** — submit a test job (Drive or upload). Confirm notification email lists full name, email, and phone.
3. **Worker payload (agent mode)** — inspect outbound webhook JSON: `full_name`, `email`, `phone`, `source`, and `uploaded_files[]` with HMAC-signed `url` values when using uploads.
4. **Signed download** — `curl -I` one signed URL from the webhook; expect `200` before `exp` lapses.
5. **Review protocol** — status page shows **masked** email/phone and contact name only; finished jobs show report link; founder share uses submitter **email** when valid (full PII in SMTP/webhook only).
6. **Persistence** — uploaded files remain under `UPLOAD_DATA_DIR/{job_id}/` until operators prune; scan HTML/PDF under `OUTPUT_DIR`.

## Related docs

- VPS deploy steps: `docs/DEPLOY-VPS.md`
- Local compose: `README.md`