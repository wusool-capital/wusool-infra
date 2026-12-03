"""GET /desktop/calendar/upcoming: the person's meetings still to come, for
Scribe's home screen and menu-bar panel. Read live from the calendar source;
nothing is stored."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from app.modules.meetings.api.auth import require_desktop_api_key
from app.modules.meetings.api.dependencies import CalendarMailboxDep, UpcomingMeetingsSourceDep
from app.modules.meetings.api.schemas import DesktopUpcomingMeetingsResponse, to_upcoming_meeting
from app.modules.meetings.application.upcoming_meetings import list_upcoming_meetings

router = APIRouter(
    prefix="/desktop", tags=["desktop"], dependencies=[Depends(require_desktop_api_key)]
)


@router.get("/calendar/upcoming")
async def list_upcoming(
    source: UpcomingMeetingsSourceDep, mailbox: CalendarMailboxDep
) -> DesktopUpcomingMeetingsResponse:
    if source is None or mailbox is None:
        return DesktopUpcomingMeetingsResponse(connected=False, meetings=[])
    meetings = await list_upcoming_meetings(source, mailbox, datetime.now(UTC))
    return DesktopUpcomingMeetingsResponse(
        connected=True, meetings=[to_upcoming_meeting(meeting) for meeting in meetings]
    )
