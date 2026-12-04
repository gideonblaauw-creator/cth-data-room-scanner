# Migration 001 — Contact fields and file uploads

**Applies to:** deployments after December 2026 contact/upload form release.

## Data store

RQ job metadata only (`job.meta["submission"]`). No SQL migration.

## Deploy order

1. Pull image/commit on VPS.
2. Set new env vars if overriding defaults (see `docs/RUNBOOK.md`).
3. Restart **both** `web` and `worker` so they share `UPLOAD_DATA_DIR`.
4. Verify with `docs/RUNBOOK.md` backend checklist.

## Backward compatibility

- Webhook field `contact` remains populated (combined string).
- Workers accept old five-argument `run_scan_job` queue entries from before this release.
- Optional legacy HTML field `contact` is still read when new fields are absent.