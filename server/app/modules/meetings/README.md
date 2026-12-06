# Meetings

Ingests meeting transcripts pushed by the WusoolScribe desktop app,
summarizes them via AWS Bedrock, and writes the existing `meetings`/`notes`
tables — every meeting files a note, org-resolved or not; the note also
links to the org's active buyer/seller role when the meeting's primary role
is one of those. Also pushes the resulting note to Attio.

This replaces Scribe's entire server-side pipeline (SQS, worker containers,
faster-whisper, its own Postgres) for the one thing the desktop app still
needs from a server: turning an already-recorded, already-locally-
transcribed meeting into a structured summary. The desktop app itself is
unchanged — it still records and transcribes locally and only pushes a
finished transcript here; recording/audio storage (S3) is out of scope.
`POST /desktop/feedback` is the one exception to "no other delivery": it
durably records the desktop app's in-app feedback form in
`feedback_submissions` (row committed before the response returns), then
schedules a `BackgroundTasks` email via SES (`bootstrap.send_feedback_email`)
— the row is the source of truth, the email is a notification about it
that runs off the request path entirely. `SesMailer` retries a transient
SES failure internally, up to 3 attempts with backoff
(`notifications/providers/ses/mailer.py`); backgrounding is what makes
that retry free of charge to the request.

Every desktop route depends on `require_desktop_caller` (`api/auth.py`).
It accepts the person's Scribe session in `X-Scribe-Session`, checked
against identity on every request. Older Scribe versions may instead send
`Authorization: Bearer <DESKTOP_API_KEY>` until the day in
`DESKTOP_API_KEY_ACCEPTED_UNTIL` (UTC), typically 30 days after Scribe 0.9.0
ships; unset means only sessions work. A bad session is refused even when a
valid key comes with it. Refusals are 401 `{"detail": {"code":
"sign_in_required"}}`.

`GET /desktop/verify` returns `{"status": "ok"}`; reaching it proves the
session or key was accepted.

Async contract, no queue: `POST /desktop/meetings` acks fast (row created,
`status=summarizing`) and schedules the actual Bedrock call as a FastAPI
`BackgroundTask` — no SQS, no separate worker process. The desktop app's
existing poll-and-sync behavior (`GET /desktop/meetings/{id}`,
`GET /desktop/meetings?install_id=`) is unchanged, and doubles as this
module's stalled-summarization recovery: both read paths attempt a
conditional `recover_stalled` flip and reschedule the background task if a
row has sat in `summarizing` past a timeout (see `application/status.py`).

Caddy's request timeout is a non-issue here: the HTTP response to the
desktop app's push returns before the Bedrock summarization call starts, so
there's no long-request-behind-a-proxy timeout to work around.

`DELETE /desktop/meetings/{install_id}/{local_recording_id}` backs the
desktop app's "also delete from Wusool server & Attio" checkbox. Soft-delete
only (`meetings.removed_at`/`notes.removed_at`) — a removed meeting is
excluded from the status/sync reads and from `matching_engine`'s prompt
context, and its Attio note is deleted first (never the reverse). Idempotent
(204 for a meeting that's missing or already removed) and 409 while the
meeting is actively `summarizing` — a *stalled* `summarizing` row is deleted
anyway, matching `application/status.py`'s own stall cutoff. See
`application/delete.py`.

`PUT /desktop/meetings/{install_id}/{local_recording_id}/user-notes` stores
notes the user edits after the first push (`meetings.user_notes`, migration
`b7e1c4d8a203`). The push itself carries the first copy as `user_notes`,
which the summary prompts read as a delimited, untrusted block (see
`domain/prompts.py`). The CRM note gets them under "Advisor notes"
(`render_note_content`); `meetings.summary` stays the summary alone, as
matching_engine reads it. A later edit rewrites that note, Attio first and
then Postgres, so an Attio failure raises and the desktop retries. The
summary isn't rerun.
404 for a missing or soft-deleted meeting. See `application/user_notes.py`.

`POST /desktop/transcripts/corrections` returns speech-to-text fix
suggestions for the desktop transcript editor. Stateless (no DB writes):
`CorrectionService` batches segments, asks Bedrock (forced tool call, via
the `CorrectorLLM` port) per batch, and drops any suggestion with an unknown
`segment_id`, an `original` that doesn't match the segment, or a no-op
`suggested`.

`GET /desktop/calendar/upcoming` lists the person's meetings that haven't
ended, soonest first, for Scribe's home screen and menu-bar panel. Nothing
is stored. The source sits behind the `UpcomingMeetingsSourcePort` port and
is picked in `bootstrap.py` from `APP_ENV`: development serves
`providers/seed/` sample meetings, and production answers
`{"connected": false}` until a Google Calendar source is added. The person
is the Scribe user signed in through `X-Scribe-Session` (identity's
`OptionalScribeUser`). Signed out, development falls back to a demo mailbox,
so the seed works without an account. Production answers 401
`{"detail": {"code": "sign_in_required"}}`.

## Structure

_New to this codebase's layering? See [the modular monolith guide](../../../../docs/internal/dev/MODULAR_MONOLITH_GUIDE.md)._

```
meetings/
  bootstrap.py       # composition root — build_* factories, no create_app()
  config.py           # Settings (pydantic-settings)
  domain/             # roles, MeetingSummary/SummaryNote, chunking, prompts,
                       #   rendering, proofread corrections + vocabulary —
                       #   framework-free, ported from Scribe
  application/        # ServiceBase + IngestMixin/StatusMixin/PublishMixin
                       #   (MeetingsService facade), SummarizationService,
                       #   application/ports/ Protocols
  persistence/        # SQLAlchemy repositories for meetings/notes,
                       #   organization lookup (wraps `organizations`),
                       #   role lookup (queries buyer_roles/seller_roles
                       #   directly -- no owning module to wrap)
  providers/          # bedrock/ (Pydantic AI agents with forced tool output
                       #   over Converse, on its own 300s-timeout boto
                       #   client — deliberately not shared with
                       #   matching_engine's), attio/ (note push)
  api/                # router.py facade + one file per desktop endpoint,
                       #   Scribe session auth (or the old key, until its cutoff)
  scripts/            # eval_proofread.py + labelled excerpts: scores
                       #   proofread models on real Bedrock
  tests/
```

Deliberately NOT wired to `matching_engine` — that module keeps reading
`meetings.summary`/`meetings.org_id` directly through the shared
`app.models.Meeting` ORM model, which is already the seam between the two.

## Database

Connects to the shared `wusool_crm` PostgreSQL database (models in
`app/models/`, migrations in `alembic/`). Reads/writes the existing
`meetings` and `notes` tables through its own repositories only. The one
exception: `feedback_submissions` (migration `d3f49e19fd35`) is a table
this module's `POST /desktop/feedback` genuinely owns — see
`persistence/feedback_repository.py` and `SCHEMA.md`.

Every meeting files a note at publish time, `org_id` or not — an org-less
note (internal/general/investor, or a company that never resolved) still
gets written, just with `organization_id`/role ids left NULL; `primary_role`
is what makes it findable/filterable without an org to anchor it. When the
meeting's primary role is buyer or seller, the note also links to that org's
most-recently-created active `buyer_roles`/`seller_roles` row via
`buyer_role_id`/`seller_role_id` — never both, and never guessed when no
active row exists. `meetings.note_id` is written back once the note exists,
so a meeting can be traced to the CRM note it produced (Postgres-only —
Attio has no meeting object). `meetings.removed_at` (migration
`0d2458f0af59`) is the desktop delete flow's soft-delete marker, mirroring
`notes.removed_at`.

Publishing a meeting records a `meeting.published` activity, and deleting one
records `meeting.deleted`, each linked to the `meetings` row and attributed to the
Scribe install (a device, not a person). They are anchored on
the meeting's organization, or on the meeting itself when it has none, and are
written through `app.modules.activities` on the same session as the meeting.

The same writes also mirror into the `core` schema through the crm core mirror, in
the same transaction. A meeting goes to `comms.meetings`, keyed on its install and
recording id, so a meeting without an install id is not mirrored. Each note goes to
`core.notes`, and each delete marks its row removed.

## Setup

Config comes from the repo-root `server/.env` (see `.env.example` there).
Relevant variables: `DATABASE_URL`, `DESKTOP_API_KEY` and
`DESKTOP_API_KEY_ACCEPTED_UNTIL` (older Scribe versions only), `AWS_REGION`,
`AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` (optional — omit to use the
standard AWS credential provider chain), `AWS_BEDROCK_MODEL_ID`,
`SUMMARY_MAX_TOKENS`/`SUMMARY_MAX_TOKENS_PER_CHUNK`,
`MAX_CONCURRENT_SUMMARIES`, `MAX_TRANSCRIPT_CHARS`,
`ATTIO_API_KEY` (notes are pushed to Attio's `note` object unconditionally,
including org-less ones).

## Testing

```bash
uv run pytest
```

## Where to go next

New to this module? See [`HOW-TO-READ.md`](HOW-TO-READ.md).
