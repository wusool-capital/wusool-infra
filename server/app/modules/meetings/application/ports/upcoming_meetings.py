"""A Google Calendar source over `google_workspace.CalendarClient` replaces the seed here."""

from datetime import datetime
from typing import Protocol

from app.modules.meetings.domain.upcoming_meeting import UpcomingMeeting


class UpcomingMeetingsSourcePort(Protocol):
    async def upcoming(self, mailbox: str, now: datetime) -> list[UpcomingMeeting]: ...
