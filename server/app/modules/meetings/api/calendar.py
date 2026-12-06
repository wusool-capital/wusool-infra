"""GET /desktop/calendar/upcoming. Read live on every call, so nothing goes stale or is stored."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from app.modules.meetings.api.auth import require_desktop_caller
from app.modules.meetings.api.dependencies import CalendarMailboxDep, UpcomingMeetingsSourceDep
from app.modules.meetings.api.schemas import DesktopUpcomingMeetingsResponse, to_upcoming_meeting
from app.modules.meetings.application.errors import CalendarNotConnectedError
from app.modules.meetings.application.upcoming_meetings import list_upcoming_meetings

router = APIRouter(
    prefix="/desktop", tags=["desktop"], dependencies=[Depends(require_desktop_caller)]
)


@router.get("/calendar/upcoming")
async def list_upcoming(
    source: UpcomingMeetingsSourceDep, mailbox: CalendarMailboxDep
) -> DesktopUpcomingMeetingsResponse:
    # Without a person (an older Scribe on the shared key) production has no calendar to read.
    if mailbox is None or source is None:
        return DesktopUpcomingMeetingsResponse(connected=False, meetings=[])
    try:
        meetings = await list_upcoming_meetings(source, mailbox, datetime.now(UTC))
    except CalendarNotConnectedError:
        return DesktopUpcomingMeetingsResponse(connected=False, meetings=[])
    return DesktopUpcomingMeetingsResponse(
        connected=True, meetings=[to_upcoming_meeting(meeting) for meeting in meetings]
    )
