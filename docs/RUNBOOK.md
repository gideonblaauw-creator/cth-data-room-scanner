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

**Retention / deletion:** periods for uploads, reports, Drive copies, agent workbench data, and Redis keys `cth:privacy_authorization:*` are **pending legal sign-off**. **Gideon** must define and document deletion schedules before enabling automated pruning. Until then, operators delete manually; the app does not expire authorization records automatically.

The worker runs Growth desk retry sweeps on the same interval as agent timeout sweeps when logging is enabled.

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