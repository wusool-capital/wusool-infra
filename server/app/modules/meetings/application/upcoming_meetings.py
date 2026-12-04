"""Lists what Scribe shows under "Coming up": meetings not yet ended, soonest first."""

from datetime import datetime

from app.modules.meetings.application.ports.upcoming_meetings import UpcomingMeetingsSourcePort
from app.modules.meetings.domain.upcoming_meeting import UpcomingMeeting


async def list_upcoming_meetings(
    source: UpcomingMeetingsSourcePort, mailbox: str, now: datetime
) -> list[UpcomingMeeting]:
    meetings = await source.upcoming(mailbox, now)
    return sorted(
        (meeting for meeting in meetings if not meeting.has_ended(now)),
        key=lambda meeting: meeting.starts_at,
    )
