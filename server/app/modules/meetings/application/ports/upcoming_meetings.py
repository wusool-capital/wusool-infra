"""Where a person's upcoming meetings come from. The seed implements it today;
a Google Calendar source over `google_workspace.CalendarClient` replaces it."""

from datetime import datetime
from typing import Protocol

from app.modules.meetings.domain.upcoming_meeting import UpcomingMeeting


class UpcomingMeetingsSourcePort(Protocol):
    async def upcoming(self, mailbox: str, now: datetime) -> list[UpcomingMeeting]: ...
