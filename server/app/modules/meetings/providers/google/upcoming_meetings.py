"""A person's upcoming meetings, read live from their own Google Calendar grant."""

from datetime import datetime, timedelta
from urllib.parse import urlsplit

from app.modules.google_workspace import Attendee, CalendarClient, CalendarEvent, NotConnected
from app.modules.meetings.application.errors import CalendarNotConnectedError
from app.modules.meetings.domain.upcoming_meeting import (
    AttendeeResponse,
    CalendarEventType,
    ConferenceProvider,
    MeetingAttendee,
    MeetingPerson,
    UpcomingMeeting,
)

# Covers a meeting under way since this morning and the coming week Scribe can show.
_LOOK_BACK = timedelta(hours=12)
_LOOK_AHEAD = timedelta(days=7)
# Bounds one refresh; a week rarely holds more than a page of meetings.
_MAX_EVENTS = 500
_DEFAULT_LENGTH = timedelta(minutes=30)

_RESPONSES = {
    "accepted": AttendeeResponse.ACCEPTED,
    "declined": AttendeeResponse.DECLINED,
    "tentative": AttendeeResponse.TENTATIVE,
}


_EVENT_TYPES = {
    "focusTime": CalendarEventType.FOCUS_TIME,
    "outOfOffice": CalendarEventType.OUT_OF_OFFICE,
    "workingLocation": CalendarEventType.WORKING_LOCATION,
}
# Not meetings by any reading, so Scribe never offers to show them.
_HIDDEN_EVENT_TYPES = frozenset({"birthday", "fromGmail"})


class GoogleUpcomingMeetings:
    def __init__(self, calendar: CalendarClient) -> None:
        self._calendar = calendar

    async def upcoming(self, mailbox: str, now: datetime) -> list[UpcomingMeeting]:
        events: list[CalendarEvent] = []
        page_token: str | None = None
        try:
            while len(events) < _MAX_EVENTS:
                page = await self._calendar.upcoming_page(
                    mailbox, now - _LOOK_BACK, now + _LOOK_AHEAD, page_token
                )
                events.extend(page.events)
                page_token = page.next_page_token
                if page_token is None:
                    break
        except NotConnected as error:
            raise CalendarNotConnectedError(mailbox) from error
        meetings = (to_upcoming_meeting(event) for event in events)
        return [meeting for meeting in meetings if meeting is not None]


def to_upcoming_meeting(event: CalendarEvent) -> UpcomingMeeting | None:
    if event.cancelled or event.starts_at is None or event.event_type in _HIDDEN_EVENT_TYPES:
        return None
    ends_at = event.ends_at or event.starts_at + (
        timedelta(days=1) if event.all_day else _DEFAULT_LENGTH
    )
    return UpcomingMeeting(
        id=event.source_id,
        title=event.subject or "",
        starts_at=event.starts_at,
        ends_at=max(ends_at, event.starts_at),
        all_day=event.all_day,
        location=event.location,
        join_url=event.join_url,
        provider=detect_provider(event.join_url, event.conference_name),
        organizer=(
            MeetingPerson(name=event.organizer_name, email=event.organizer)
            if event.organizer
            else None
        ),
        attendees=tuple(_attendee(a) for a in event.attendees if not a.resource),
        description=event.description,
        event_type=_EVENT_TYPES.get(event.event_type or "", CalendarEventType.DEFAULT),
        self_response=_self_response(event.attendees),
    )


def detect_provider(join_url: str | None, conference_name: str | None) -> ConferenceProvider | None:
    if join_url is None:
        return None
    host = (urlsplit(join_url).hostname or "").lower()
    name = (conference_name or "").lower()
    if host == "meet.google.com" or "google meet" in name:
        return ConferenceProvider.GOOGLE_MEET
    if host == "zoom.us" or host.endswith(".zoom.us") or "zoom" in name:
        return ConferenceProvider.ZOOM
    if host in {"teams.microsoft.com", "teams.live.com"} or "teams" in name:
        return ConferenceProvider.TEAMS
    return ConferenceProvider.OTHER


def _self_response(attendees: tuple[Attendee, ...]) -> AttendeeResponse | None:
    for attendee in attendees:
        if attendee.is_self:
            return _response(attendee.response_status)
    return None


def _response(status: str | None) -> AttendeeResponse:
    return _RESPONSES.get(status or "", AttendeeResponse.NEEDS_ACTION)


def _attendee(attendee: Attendee) -> MeetingAttendee:
    return MeetingAttendee(
        name=attendee.name,
        email=attendee.address,
        response=_response(attendee.response_status),
        is_self=attendee.is_self,
    )
