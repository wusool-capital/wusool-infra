"""Composition root for this module: holds the `build_*` factory functions
`api/dependencies.py` consumes instead of constructing concrete persistence/
provider classes inline. Sits at the module root, outside `domain/`/
`application/`, so — unlike those two layers — it is free to import
`persistence/`/`providers/` concrete classes here; it still never imports
`fastapi`/`pydantic` since nothing here needs them.

NOT the deployed entrypoint — `server/main.py` wires the real router in (a
later phase), the same way `matching_engine`'s `bootstrap.py` factories are
consumed by its `api/dependencies.py` rather than by its own `create_app()`.
"""

import asyncio
import logging
from functools import lru_cache
from typing import Literal
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.activities import SqlAlchemyActivityRecorder
from app.modules.attio import attio_is_test
from app.modules.attio.providers.attio.notes import AttioNoteWriter
from app.modules.connections import connect_enabled, user_token_source
from app.modules.google_workspace import CalendarClient
from app.modules.meetings.application.corrections import CorrectionService
from app.modules.meetings.application.ports.note_writer import NoteWriterPort
from app.modules.meetings.application.ports.upcoming_meetings import UpcomingMeetingsSourcePort
from app.modules.meetings.application.service import MeetingsService
from app.modules.meetings.application.summarize import SummarizationService
from app.modules.meetings.config import get_settings
from app.modules.meetings.persistence.database import get_sessionmaker
from app.modules.meetings.persistence.feedback_repository import FeedbackRepository
from app.modules.meetings.persistence.meetings_repository import MeetingsRepository
from app.modules.meetings.persistence.notes_repository import NotesRepository
from app.modules.meetings.persistence.organization_lookup import OrganizationLookup
from app.modules.meetings.persistence.role_lookup import RoleLookup
from app.modules.meetings.providers.bedrock.client import BedrockConverseClient
from app.modules.meetings.providers.google.upcoming_meetings import GoogleUpcomingMeetings
from app.modules.meetings.providers.seed.upcoming_meetings import SeedUpcomingMeetings
from app.modules.notifications import EmailSenderPort, SesMailer, get_ses_client

logger = logging.getLogger(__name__)

# Keeps each correction call's output well inside the model's token limit.
_CORRECTION_MAX_CHARS_PER_BATCH = 12_000
_MAX_CONCURRENT_CORRECTION_CALLS = 4


def build_meetings_repository(session: AsyncSession) -> MeetingsRepository:
    return MeetingsRepository(session)


def build_notes_repository(session: AsyncSession) -> NotesRepository:
    return NotesRepository(session)


def build_organization_lookup(session: AsyncSession) -> OrganizationLookup:
    return OrganizationLookup(session)


def build_role_lookup(session: AsyncSession) -> RoleLookup:
    return RoleLookup(session)


def build_feedback_repository(session: AsyncSession) -> FeedbackRepository:
    return FeedbackRepository(session)


def build_feedback_mailer() -> EmailSenderPort:
    settings = get_settings()
    client = get_ses_client(
        region_name=settings.aws_region,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
    )
    return SesMailer(client)


def build_bedrock_client() -> BedrockConverseClient:
    return BedrockConverseClient()


def build_note_writer() -> NoteWriterPort:
    """Always a writer now. The gate this used to have returned `None` when
    `ATTIO_NOTE_OBJECT_SLUG` was unset, because the unified `note` object
    existed only in SOURCE and DEV Attio had no equivalent. With one SOURCE
    workspace serving both environments there is no deployment left without
    it, and keeping the gate would mean note pushes silently stopping if
    someone left the slug blank in a secrets map — the exact
    silent-misconfiguration failure the `is_test` work exists to remove.
    """
    return AttioNoteWriter(is_test=attio_is_test(), note_type="Meeting")


def build_summarization_service() -> SummarizationService:
    settings = get_settings()
    return SummarizationService(
        build_bedrock_client(),
        model_id=settings.aws_bedrock_model_id,
        summary_max_tokens=settings.summary_max_tokens,
        summary_max_tokens_per_chunk=settings.summary_max_tokens_per_chunk,
    )


def build_correction_service() -> CorrectionService:
    settings = get_settings()
    return CorrectionService(
        build_bedrock_client(),
        model_id=settings.correction_model_id,
        max_tokens=settings.correction_max_tokens,
        max_chars_per_batch=_CORRECTION_MAX_CHARS_PER_BATCH,
        gate=_correction_semaphore(),
    )


@lru_cache
def _correction_semaphore() -> asyncio.Semaphore:
    """Process-wide, like `_summary_semaphore`, but separate so corrections
    can't starve summarization of Bedrock capacity."""
    return asyncio.Semaphore(_MAX_CONCURRENT_CORRECTION_CALLS)


@lru_cache
def _summary_semaphore() -> asyncio.Semaphore:
    """Process-wide, built once — see `ServiceBase`'s docstring for why
    this cannot be built per-`MeetingsService` (one is constructed fresh
    per request)."""
    return asyncio.Semaphore(get_settings().max_concurrent_summaries)


def build_meetings_service(session: AsyncSession) -> MeetingsService:
    """`session` backs `meetings_repository`/`notes_repository`/
    `organization_lookup` — every method call the returned service makes
    must happen before that session closes. Do not hand a service built
    this way to `BackgroundTasks` — use `run_summarize_and_publish` for
    background work instead, which owns its own session.
    """
    return MeetingsService(
        meetings_repository=build_meetings_repository(session),
        notes_repository=build_notes_repository(session),
        organization_lookup=build_organization_lookup(session),
        role_lookup=build_role_lookup(session),
        summarization_service=build_summarization_service(),
        note_writer=build_note_writer(),
        summary_semaphore=_summary_semaphore(),
        # Same session as the repositories, so the event commits with the meeting.
        activity_recorder=SqlAlchemyActivityRecorder(session),
    )


async def run_summarize_and_publish(meeting_id: UUID) -> None:
    """The `BackgroundTasks` entrypoint for summarization — opens and owns
    its own session/service, independent of whatever request-scoped
    session triggered it.

    Never share a request's `MeetingsService` (built by
    `build_meetings_service`) with a background task: that session is
    committed and closed as soon as the triggering request's dependency
    generator resumes, which happens once the response is on its way —
    not guaranteed to be after a scheduled background task has run. Using
    an already-closed/rolled-back session from a background task would
    silently drop this call's writes (`mark_completed`/`mark_failed`), or
    raise on first use if the underlying connection was already returned
    to the pool.

    `PublishMixin.summarize_and_publish` never raises (it converts a
    failure into `mark_failed` itself), so the only thing this wrapper
    adds is committing that write — logged, not re-raised, since this
    runs detached from any request with no one to hand an exception to.
    """
    async with get_sessionmaker()() as session:
        service = build_meetings_service(session)
        try:
            await service.summarize_and_publish(meeting_id)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.error("run_summarize_and_publish_failed", extra={"meeting_id": str(meeting_id)})


async def send_feedback_email(
    *,
    mailer: EmailSenderPort,
    submission_id: UUID,
    to: list[str],
    from_addr: str,
    subject: str,
    body: str,
) -> None:
    """The `BackgroundTasks` entrypoint for `POST /desktop/feedback`'s
    email notification — scheduled only after the feedback row already
    committed (see `api/feedback.py`), so nothing here can lose the
    submission itself; it only decides whether `email_sent` ends up
    `True`. `mailer` is passed in (the same `FeedbackMailerDep` the
    request already resolved) rather than built here, so tests can still
    substitute a fake via `dependency_overrides` the normal way.

    Runs off the request path entirely, same reasoning as
    `run_summarize_and_publish`: a request-scoped session is committed and
    closed as soon as the triggering request's dependency generator
    resumes, not guaranteed to still be open once a scheduled background
    task actually runs. `SesMailer.send` already retries a transient SES
    failure internally (`providers/ses/mailer.py`) — backgrounding this
    step is what makes that retry (with real backoff delays) free: no
    request is waiting on it.

    Never raises — logged only, since this runs detached from any request
    with no one to hand an exception to. A submission whose email
    ultimately failed simply keeps `email_sent=False`, which is the
    intended, queryable signal (see `app/models/feedback_submission.py`).
    """
    try:
        await mailer.send(to=to, from_addr=from_addr, subject=subject, body=body)
    except Exception:
        logger.exception(
            "desktop_feedback_email_failed", extra={"submission_id": str(submission_id)}
        )
        return

    async with get_sessionmaker()() as session:
        try:
            await build_feedback_repository(session).mark_email_sent(id=submission_id)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.error(
                "desktop_feedback_mark_email_sent_failed",
                extra={"submission_id": str(submission_id)},
            )


# Lets development show the seed to a signed-out Scribe, so it can be tried without an account.
DEV_CALENDAR_MAILBOX = "you@example.com"


def _is_development() -> bool:
    return get_settings().app_env == "development"


@lru_cache
def _google_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(20.0))


def build_google_upcoming_meetings() -> UpcomingMeetingsSourcePort | None:
    if not connect_enabled():
        return None
    tokens = user_token_source(_google_http())
    if tokens is None:
        return None
    return GoogleUpcomingMeetings(CalendarClient(_google_http(), tokens))


def build_upcoming_meetings_source(
    via: Literal["session", "key"],
) -> UpcomingMeetingsSourcePort | None:
    """A signed-in person reads Google; sample meetings reach only signed-out dev callers."""
    if via == "session":
        return build_google_upcoming_meetings()
    return SeedUpcomingMeetings() if _is_development() else None


def resolve_calendar_mailbox(signed_in_email: str | None) -> str | None:
    """The signed-in person's address; signed out, only development has one."""
    if signed_in_email is not None:
        return signed_in_email
    return DEV_CALENDAR_MAILBOX if _is_development() else None
