"""GET /desktop/verify: a credentials check for Scribe. `require_desktop_caller`
does the work, so reaching the handler proves the session or key is accepted.
No DB session, so a brief Postgres outage can't fail it.
"""

from fastapi import APIRouter, Depends

from app.modules.meetings.api.auth import require_desktop_caller
from app.modules.meetings.api.schemas import DesktopVerifyResponse

router = APIRouter(
    prefix="/desktop", tags=["desktop"], dependencies=[Depends(require_desktop_caller)]
)


@router.get("/verify")
async def verify_desktop_config() -> DesktopVerifyResponse:
    return DesktopVerifyResponse()
