"""Desktop authentication: the person's Scribe session, or the old shared
`DESKTOP_API_KEY` until `DESKTOP_API_KEY_ACCEPTED_UNTIL`, so Scribe versions
from before sign-in keep working while they update.
"""

import hmac
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import Depends, Header

from app.modules.identity import OptionalScribeUser, sign_in_required
from app.modules.meetings.config import get_settings

_BEARER_PREFIX = "Bearer "


@dataclass(frozen=True, slots=True)
class DesktopCaller:
    """Who called: a signed-in person, or an older Scribe holding only the shared key."""

    email: str | None
    via: Literal["session", "key"]


def today_utc() -> date:
    return datetime.now(UTC).date()


def _key_accepted(authorization: str | None, today: date) -> bool:
    if authorization is None or not authorization.startswith(_BEARER_PREFIX):
        return False
    settings = get_settings()
    key, until = settings.desktop_api_key, settings.desktop_api_key_accepted_until
    if key is None or until is None or today > until:
        return False
    return hmac.compare_digest(authorization[len(_BEARER_PREFIX) :], key)


async def require_desktop_caller(
    user: OptionalScribeUser,
    today: Annotated[date, Depends(today_utc)],
    authorization: Annotated[str | None, Header()] = None,
) -> DesktopCaller:
    # A bad session is refused inside optional_scribe_user, even if a valid key came too.
    if user is not None:
        return DesktopCaller(email=user.email, via="session")
    if _key_accepted(authorization, today):
        return DesktopCaller(email=None, via="key")
    raise sign_in_required()


DesktopCallerDep = Annotated[DesktopCaller, Depends(require_desktop_caller)]
