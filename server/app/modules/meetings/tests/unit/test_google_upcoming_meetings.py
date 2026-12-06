"""GoogleUpcomingMeetings: Google events become Scribe's meetings, and a missing grant asks Scribe
to offer Connect. No real Google calls: the calendar client is faked."""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.google_workspace import Attendee, CalendarEvent, CalendarPage, NotConnected
from app.modules.meetings.application.errors import CalendarNotConnectedError
from app.modules.meetings.domain.upcoming_meeting import (
    AttendeeResponse,
    CalendarEventType,
    ConferenceProvider,
)
from app.modules.meetings.providers.google.upcoming_meetings import (
    GoogleUpcomingMeetings,
    detect_provider,
    to_upcoming_meeting,
)

_NOW = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
_ME = "jules@wusoolcapital.com"


def _event(source_id: str, **overrides: object) -> CalendarEvent:
    values: dict[str, object] = {
        "source_id": source_id,
        "cancelled": False,
        "ical_uid": f"{source_id}@google.com",
        "starts_at": _NOW + timedelta(hours=1),
        "all_day": False,
        "subject": "Board call",
        "organizer": "omar@wusoolcapital.com",
        "attendees": (
            Attendee(address=_ME, response_status="accepted", is_self=True),
            Attendee(
                address="room@resource.calendar.google.com",
                response_status=None,
                is_self=False,
                resource=True,
            ),
            Attendee(address="sara@example.com", response_status=None, is_self=False, name="Sara"),
        ),
        "organizer_name": "Omar",
        "ends_at": _NOW + timedelta(hours=1, minutes=30),
        "join_url": "https://meet.google.com/abc-defg-hij",
        "conference_name": "Google Meet",
    }
    values.update(overrides)
    return CalendarEvent(**values)  # type: ignore[arg-type]


class _Calendar:
    def __init__(self, pages: list[CalendarPage] | None = None, error: Exception | None = None):
        self.pages = pages or []
        self.error = error
        self.calls: list[tuple[str, datetime, datetime, str | None]] = []

    async def upcoming_page(
        self, mailbox: str, time_min: datetime, time_max: datetime, page_token: str | None
    ) -> CalendarPage:
        self.calls.append((mailbox, time_min, time_max, page_token))
        if self.error is not None:
            raise self.error
        return self.pages[len(self.calls) - 1]


def test_an_event_maps_to_a_meeting_without_rooms() -> None:
    meeting = to_upcoming_meeting(_event("a"))

    assert meeting is not None
    assert (meeting.title, meeting.provider, meeting.join_url) == (
        "Board call",
        ConferenceProvider.GOOGLE_MEET,
        "https://meet.google.com/abc-defg-hij",
    )
    assert meeting.organizer is not None and meeting.organizer.name == "Omar"
    assert [a.email for a in meeting.attendees] == [_ME, "sara@example.com"]
    assert meeting.attendees[1].response is AttendeeResponse.NEEDS_ACTION


@pytest.mark.parametrize(
    "overrides",
    [
        {"cancelled": True},
        {"starts_at": None},
        {"event_type": "birthday"},
        {"event_type": "fromGmail"},
    ],
)
def test_cancelled_undated_birthday_and_gmail_events_are_dropped(
    overrides: dict[str, object],
) -> None:
    assert to_upcoming_meeting(_event("x", **overrides)) is None


@pytest.mark.parametrize(
    ("google_type", "expected"),
    [
        (None, CalendarEventType.DEFAULT),
        ("default", CalendarEventType.DEFAULT),
        ("focusTime", CalendarEventType.FOCUS_TIME),
        ("outOfOffice", CalendarEventType.OUT_OF_OFFICE),
        ("workingLocation", CalendarEventType.WORKING_LOCATION),
        ("somethingNew", CalendarEventType.DEFAULT),
    ],
)
def test_special_event_types_are_kept_and_labelled(
    google_type: str | None, expected: CalendarEventType
) -> None:
    meeting = to_upcoming_meeting(_event("x", event_type=google_type))

    assert meeting is not None
    assert meeting.event_type is expected


def test_a_declined_event_is_kept_with_the_persons_reply() -> None:
    declined = (Attendee(address=_ME, response_status="declined", is_self=True),)

    meeting = to_upcoming_meeting(_event("x", attendees=declined))

    assert meeting is not None
    assert meeting.self_response is AttendeeResponse.DECLINED


def test_the_reply_is_unknown_when_the_person_is_not_a_guest() -> None:
    others = (Attendee(address="sara@example.com", response_status="accepted", is_self=False),)

    meeting = to_upcoming_meeting(_event("x", attendees=others))

    assert meeting is not None
    assert meeting.self_response is None
    assert to_upcoming_meeting(_event("y")).self_response is AttendeeResponse.ACCEPTED  # type: ignore[union-attr]


def test_a_missing_end_gets_a_sensible_length() -> None:
    timed = to_upcoming_meeting(_event("t", ends_at=None))
    all_day = to_upcoming_meeting(_event("d", ends_at=None, all_day=True))

    assert timed is not None and timed.ends_at - timed.starts_at == timedelta(minutes=30)
    assert all_day is not None and all_day.ends_at - all_day.starts_at == timedelta(days=1)


@pytest.mark.parametrize(
    ("url", "name", "expected"),
    [
        ("https://meet.google.com/x", None, ConferenceProvider.GOOGLE_MEET),
        ("https://us02web.zoom.us/j/1", None, ConferenceProvider.ZOOM),
        ("https://teams.microsoft.com/l/x", None, ConferenceProvider.TEAMS),
        ("https://example.com/call", "Zoom Meeting", ConferenceProvider.ZOOM),
        ("https://whereby.com/room", None, ConferenceProvider.OTHER),
        (None, "Google Meet", None),
    ],
)
def test_the_provider_comes_from_the_link_or_the_conference_name(
    url: str | None, name: str | None, expected: ConferenceProvider | None
) -> None:
    assert detect_provider(url, name) is expected


async def test_pages_are_followed_over_the_coming_week() -> None:
    calendar = _Calendar(
        pages=[
            CalendarPage(events=(_event("a"),), next_page_token="p2", next_sync_token=None),
            CalendarPage(events=(_event("b"),), next_page_token=None, next_sync_token=None),
        ]
    )

    meetings = await GoogleUpcomingMeetings(calendar).upcoming(_ME, _NOW)  # type: ignore[arg-type]

    assert [m.id for m in meetings] == ["a", "b"]
    mailbox, time_min, time_max, _ = calendar.calls[0]
    assert (mailbox, time_min, time_max) == (
        _ME,
        _NOW - timedelta(hours=12),
        _NOW + timedelta(days=7),
    )
    assert calendar.calls[1][3] == "p2"


async def test_no_google_grant_asks_scribe_to_offer_connect() -> None:
    calendar = _Calendar(error=NotConnected(_ME))

    with pytest.raises(CalendarNotConnectedError):
        await GoogleUpcomingMeetings(calendar).upcoming(_ME, _NOW)  # type: ignore[arg-type]
