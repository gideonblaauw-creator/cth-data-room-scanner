# N1228-G21 — CTH-GROWTH-013 submission logging dry run

**Run:** 2026-12-29 (wave C)  
**Maker branch:** `cursor/night-1228-g21-logging-dry-run`  
**Scanner input ref:** PR #20 head `cursor/growth-desk-logging-bc51` @ `084e37df6c62a12d7db03e12cafd1733810d85e5` [source: `git rev-parse` on VM, PR #20 via GitHub API]

## Scope

| Input | Status | Notes |
|-------|--------|-------|
| `cth-data-room-scanner` (this repo) | **RUN** | Synthetic submissions; Monday/Slack stubbed |
| `cth-naturalkeel` @ `cursor/growth-submission-logging-9888` (PR #9) | **BLOCKED** | `git clone` → remote: Repository not found [source: VM shell] |
| `mubon-workshop` / `specs/app-submission-logging-spec.md` @ `cursor/growth-remaining-0263` (PR #13) | **BLOCKED** | Same clone failure; GitHub contents API 404 [source: VM shell, `cursor-github` get_file_contents] |

Cross-app field parity against `app-submission-logging-spec.md` was **not** executed on this VM. DataroomScanner checks below use **PR #20** and `docs/migrations/002_growth_desk_monday_slack.md` as the named spec surrogate [source: repo tree + PR #20 body].

## Safety

- No live Monday GraphQL or Slack webhook traffic (`_graphql` / `post_growth_slack_message` patched) [source: `scripts/logging_dry_run_capture.py`].
- Tokens in the capture script are literal stubs (`dry-run-stub-token-not-live`, `hooks.slack.invalid`) [source: same script].
- Synthetic PII domains only (`*.synthetic.cth.invalid`, `dry-run@…`) [source: payload JSON in this folder].

## DataroomScanner — synthetic flow

**Harness:** `python3 scripts/logging_dry_run_capture.py` and `python3 -m pytest tests/test_growth_desk.py -v` (11 passed) [source: VM pytest output].

### Consent gating

| Case | Monday calls | Slack calls | Result |
|------|-------------|-------------|--------|
| Submission **without** `privacy_authorization_at` | 0 | 0 | Growth desk sync skipped [source: `dataroom-scanner-payloads.json` → `consent_gate_without_authorization`] |
| Form POST without privacy checkbox | enqueue not called | — | [source: `tests/test_growth_desk.py::TestFormConsentEnforcement`] |

Growth desk logging requires `has_recorded_authorization(submission)` [source: `app/growth_desk/sync.py` `_execute_phase`].

### Idempotency

| Case | Behavior |
|------|----------|
| Intake retry with existing `monday_item_id` + `intake_slack_sent` | `update_submission_item` once; no second Slack intake [source: capture `idempotency_intake_retry`; `tests/test_growth_desk.py::test_intake_idempotent_on_retry`] |
| Phase already `phases[phase] == "ok"` | Phase skipped (no duplicate Monday/Slack) [inference: `sync._execute_phase`] |

### Monday payload fields (intake)

Expected per migration doc / PR #20: company, source app, email, verdict, consent basis, restricted ops link, submission UUID; optional fit GO on later updates [source: `docs/migrations/002_growth_desk_monday_slack.md`, PR #20].

Captured column map keys (placeholder IDs): `text_mkplaceholder_company`, `text_mkplaceholder_source_app`, `email_mkplaceholder_email`, `status_mkplaceholder_verdict`, `text_mkplaceholder_consent_basis`, `link_mkplaceholder_ops_link`, `text_mkplaceholder_submission_id` [source: `monday-intake-column-values.json`].

| Spec field | Captured value (synthetic) | Match |
|------------|---------------------------|-------|
| Company | `N1228 Synthetic Ventures` | yes |
| Source app | `DataroomScanner` (exact) | yes |
| Email | `dry-run@synthetic.cth.invalid` | yes |
| Verdict (intake) | `Pending` | yes |
| Consent basis | `Ley 1581 — notice 2026-12-28 — no marketing opt-in` | yes |
| Restricted link | `…/dataroom/status/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee` (ops URL, not report token) | yes |
| Submission ID | full UUID | yes |

### Phase updates

| Phase | Monday verdict label | Slack status token | PII in Slack |
|-------|---------------------|-------------------|--------------|
| `scan_complete` (pending review) | `Maybe` (`tier2`) | `scan_complete_pending_review` | none (ref `DS-aaaaaaaa` only) [source: `dataroom-scanner-payloads.json`] |
| `review_released` | `Strong` (`go_phase1`) | `review_released` | none |
| Fit GO on release | not auto-set | — | [source: `tests/test_growth_desk.py::test_review_released_does_not_set_fit_go`] |

### Slack privacy

Intake message pattern: `[DataroomScanner] New submission — ref DS-aaaaaaaa — status: intake` — no company name, email, or founder name [source: `slack-messages.json`, `tests/test_growth_desk.py::test_intake_creates_monday_and_slack`].

## Artifacts

| File | Purpose |
|------|---------|
| `dataroom-scanner-payloads.json` | Full capture (phases, consent gate, idempotency) |
| `monday-intake-column-values.json` | Monday `columnValues` at intake |
| `slack-messages.json` | Stubbed Slack bodies |
| `naturalkeel-and-spec-BLOCKED.json` | Missing-input record |

## Verdict (maker self-check)

- **DataroomScanner:** payload shape, consent gate, idempotency, and no-live-write constraints **satisfied** for the synthetic dry run on this VM [inference from tests + capture].
- **Natural Keel + canonical mubon spec:** **BLOCKED (missing input)** — checker should treat cross-app spec diff as out of scope until clones are reachable.

No PDF or font assets were produced in this run (not applicable) [inference].