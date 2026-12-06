"""Framework-free, so any calendar source (seed today, Google later) can map into it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

__all__ = [
    "AttendeeResponse",
    "CalendarEventType",
    "ConferenceProvider",
    "MeetingAttendee",
    "MeetingPerson",
    "UpcomingMeeting",
]


class ConferenceProvider(StrEnum):
    GOOGLE_MEET = "google_meet"
    ZOOM = "zoom"
    TEAMS = "teams"
    OTHER = "other"


class CalendarEventType(StrEnum):
    DEFAULT = "default"
    FOCUS_TIME = "focus_time"
    OUT_OF_OFFICE = "out_of_office"
    WORKING_LOCATION = "working_location"


class AttendeeResponse(StrEnum):
    ACCEPTED = "accepted"
    DECLINED = "declined"
    TENTATIVE = "tentative"
    NEEDS_ACTION = "needs_action"


@dataclass(frozen=True, slots=True)
class MeetingPerson:
    name: str | None
    email: str


@dataclass(frozen=True, slots=True)
class MeetingAttendee:
    name: str | None
    email: str
    response: AttendeeResponse
    is_self: bool


@dataclass(frozen=True, slots=True)
class UpcomingMeeting:
    id: str
    title: str
    starts_at: datetime
    ends_at: datetime
    all_day: bool
    location: str | None
    join_url: str | None
    provider: ConferenceProvider | None
    organizer: MeetingPerson | None
    attendees: tuple[MeetingAttendee, ...]
    description: str | None
    event_type: CalendarEventType = CalendarEventType.DEFAULT
    # The person's own reply; None when they are not on the guest list.
    self_response: AttendeeResponse | None = None

    def has_ended(self, now: datetime) -> bool:
        return self.ends_at <= now

    def hidden_from_older_clients(self) -> bool:
        """Scribe builds without kind filters never asked for declined or special events."""
        return (
            self.self_response is AttendeeResponse.DECLINED
            or self.event_type is not CalendarEventType.DEFAULT
        )
