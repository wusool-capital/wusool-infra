"""A meeting on someone's calendar that Scribe can show and join. Framework-free;
whichever calendar source fills it (seed today, Google later) maps into this."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

__all__ = [
    "AttendeeResponse",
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

    def has_ended(self, now: datetime) -> bool:
        return self.ends_at <= now
