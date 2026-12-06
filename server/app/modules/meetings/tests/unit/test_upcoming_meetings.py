"""GET /desktop/calendar/upcoming: the dev-only seed, the not-ended/soonest-first
rule, and the production "not connected" answer. No database is involved."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import app.modules.meetings.bootstrap as bootstrap
from app.modules.identity import SignedInUser, optional_scribe_user
from app.modules.meetings.api.calendar import router as calendar_router
from app.modules.meetings.application.errors import CalendarNotConnectedError
from app.modules.meetings.application.upcoming_meetings import list_upcoming_meetings
from app.modules.meetings.domain.upcoming_meeting import (
    AttendeeResponse,
    CalendarEventType,
    UpcomingMeeting,
)
from app.modules.meetings.providers.seed.upcoming_meetings import SeedUpcomingMeetings
from app.modules.utilities.api.handlers import register_exception_handlers

_KEY = "test-desktop-api-key"  # matches conftest.py's DESKTOP_API_KEY default
_NOW = datetime(2026, 12, 3, 13, 7, tzinfo=UTC)
_MAILBOX = "person@example.com"


def _meeting(meeting_id: str, start_offset: timedelta, length: timedelta) -> UpcomingMeeting:
    return UpcomingMeeting(
        id=meeting_id,
        title=meeting_id,
        starts_at=_NOW + start_offset,
        ends_at=_NOW + start_offset + length,
        all_day=False,
        location=None,
        join_url=None,
        provider=None,
        organizer=None,
        attendees=(),
        description=None,
    )


class _FixedSource:
    def __init__(self, meetings: list[UpcomingMeeting]) -> None:
        self.meetings = meetings

    async def upcoming(self, mailbox: str, now: datetime) -> list[UpcomingMeeting]:
        return self.meetings


async def test_seed_has_a_live_meeting_and_one_starting_soon() -> None:
    meetings = await SeedUpcomingMeetings().upcoming(_MAILBOX, _NOW)
    timed = [m for m in meetings if not m.all_day]
    assert any(m.starts_at <= _NOW < m.ends_at for m in timed)
    assert any(timedelta(0) < m.starts_at - _NOW <= timedelta(hours=1) for m in timed)
    assert all(m.ends_at > m.starts_at for m in meetings)
    assert all(not m.has_ended(_NOW) for m in meetings)


async def test_seed_shows_every_kind_scribe_can_filter() -> None:
    meetings = await SeedUpcomingMeetings().upcoming(_MAILBOX, _NOW)

    assert any(m.event_type is CalendarEventType.FOCUS_TIME for m in meetings)
    assert any(m.self_response is AttendeeResponse.DECLINED for m in meetings)
    assert any(
        not m.join_url and all(a.is_self for a in m.attendees) and not m.all_day for m in meetings
    )


async def test_seed_lists_the_asking_person_as_self() -> None:
    meetings = await SeedUpcomingMeetings().upcoming(_MAILBOX, _NOW)
    for meeting in meetings:
        selves = [a for a in meeting.attendees if a.is_self]
        assert [a.email for a in selves] == [_MAILBOX]


async def test_listing_drops_ended_meetings_and_sorts_by_start() -> None:
    source = _FixedSource(
        [
            _meeting("later", timedelta(hours=2), timedelta(minutes=30)),
            _meeting("ended", -timedelta(hours=1), timedelta(minutes=30)),
            _meeting("live", -timedelta(minutes=5), timedelta(minutes=30)),
        ]
    )
    meetings = await list_upcoming_meetings(source, _MAILBOX, _NOW)
    assert [m.id for m in meetings] == ["live", "later"]


async def test_declined_and_special_events_reach_only_clients_that_ask() -> None:
    base = _meeting("meeting", timedelta(hours=1), timedelta(minutes=30))
    source = _FixedSource(
        [
            base,
            replace(base, id="declined", self_response=AttendeeResponse.DECLINED),
            replace(base, id="focus", event_type=CalendarEventType.FOCUS_TIME),
        ]
    )

    older = await list_upcoming_meetings(source, _MAILBOX, _NOW)
    newer = await list_upcoming_meetings(source, _MAILBOX, _NOW, include_all=True)

    assert [m.id for m in older] == ["meeting"]
    assert sorted(m.id for m in newer) == ["declined", "focus", "meeting"]


_PERSON = SignedInUser(id="member-1", name="Jules", email="jules@wusoolcapital.com")


def _client(
    monkeypatch: pytest.MonkeyPatch, app_env: str, user: SignedInUser | None = None
) -> AsyncClient:
    monkeypatch.setattr(bootstrap, "get_settings", lambda: SimpleNamespace(app_env=app_env))
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(calendar_router)
    app.dependency_overrides[optional_scribe_user] = lambda: user
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_development_returns_the_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    async with _client(monkeypatch, "development") as client:
        response = await client.get(
            "/desktop/calendar/upcoming", headers={"Authorization": f"Bearer {_KEY}"}
        )
    assert response.status_code == 200
    body = response.json()
    assert body["connected"] is True
    first = body["meetings"][0]
    assert set(first) == {
        "id",
        "title",
        "start",
        "end",
        "is_all_day",
        "location",
        "join_url",
        "provider",
        "organizer",
        "attendees",
        "description",
        "event_type",
        "self_response",
    }
    starts = [m["start"] for m in body["meetings"]]
    assert starts == sorted(starts)


async def test_production_older_scribe_on_the_key_is_not_connected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, "production") as client:
        response = await client.get(
            "/desktop/calendar/upcoming", headers={"Authorization": f"Bearer {_KEY}"}
        )
    assert response.status_code == 200
    assert response.json() == {"connected": False, "meetings": []}


async def test_production_signed_in_is_not_connected_yet(monkeypatch: pytest.MonkeyPatch) -> None:
    async with _client(monkeypatch, "production", _PERSON) as client:
        response = await client.get(
            "/desktop/calendar/upcoming", headers={"Authorization": f"Bearer {_KEY}"}
        )
    assert response.status_code == 200
    assert response.json() == {"connected": False, "meetings": []}


class _RecordingSource:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.mailboxes: list[str] = []

    async def upcoming(self, mailbox: str, now: datetime) -> list[UpcomingMeeting]:
        self.mailboxes.append(mailbox)
        if self.error is not None:
            raise self.error
        start = now + timedelta(hours=1)
        return [
            replace(
                _meeting("real", timedelta(0), timedelta(0)),
                starts_at=start,
                ends_at=start + timedelta(minutes=30),
            )
        ]


async def test_a_signed_in_person_reads_their_own_google_calendar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _RecordingSource()
    monkeypatch.setattr(bootstrap, "build_google_upcoming_meetings", lambda: source)
    async with _client(monkeypatch, "development", _PERSON) as client:
        response = await client.get("/desktop/calendar/upcoming")
    body = response.json()
    assert (body["connected"], [m["id"] for m in body["meetings"]]) == (True, ["real"])
    assert source.mailboxes == [_PERSON.email]


@pytest.mark.parametrize("app_env", ["development", "production"])
async def test_a_signed_in_person_without_google_is_asked_to_connect_not_shown_samples(
    monkeypatch: pytest.MonkeyPatch, app_env: str
) -> None:
    source = _RecordingSource(error=CalendarNotConnectedError(_PERSON.email))
    monkeypatch.setattr(bootstrap, "build_google_upcoming_meetings", lambda: source)
    async with _client(monkeypatch, app_env, _PERSON) as client:
        not_connected = await client.get("/desktop/calendar/upcoming")
    monkeypatch.setattr(bootstrap, "build_google_upcoming_meetings", lambda: None)
    async with _client(monkeypatch, app_env, _PERSON) as client:
        disabled = await client.get("/desktop/calendar/upcoming")
    assert not_connected.json() == {"connected": False, "meetings": []}
    assert disabled.json() == {"connected": False, "meetings": []}


async def test_requires_a_session_or_the_desktop_key(monkeypatch: pytest.MonkeyPatch) -> None:
    async with _client(monkeypatch, "development") as client:
        missing = await client.get("/desktop/calendar/upcoming")
        wrong = await client.get(
            "/desktop/calendar/upcoming", headers={"Authorization": "Bearer nope"}
        )
    assert missing.status_code == 401
    assert wrong.status_code == 401
