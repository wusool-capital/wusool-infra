"""`/api/v1/connections/google`: connect or disconnect a person's own Gmail and Calendar.

`start` and `callback` are browser redirects, hidden from the OpenAPI spec.
"""

import logging
import secrets
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.modules.auth import (
    GoogleSignInError,
    cookie_secure,
    google_connect_url,
    google_sign_in_configured,
    public_base_url,
    session_configured,
)
from app.modules.connections.api.schemas import GoogleConnectionView
from app.modules.connections.application.service import ConnectionService
from app.modules.connections.bootstrap import connect_enabled, connection_service
from app.modules.connections.domain.connection import Connection, RefusalReason
from app.modules.connections.domain.errors import ConnectRefused
from app.modules.google_workspace import CALENDAR_READONLY, GMAIL_READONLY
from app.modules.identity import CurrentUser, IdentityService, identity_service
from app.modules.utilities.api.problems import ProblemDetail, problem

logger = logging.getLogger(__name__)

_PROBLEMS: dict[int | str, dict[str, type[ProblemDetail]]] = {
    status_code: {"model": ProblemDetail} for status_code in (401, 403, 409, 502, 503)
}
router = APIRouter(prefix="/api/v1/connections", tags=["connections"], responses=_PROBLEMS)

STATE_COOKIE = "engine_connect"
_STATE_PATH = "/api/v1/connections"
_RETURN_PATH = "/profile"

Service = Annotated[ConnectionService, Depends(connection_service)]
Identity = Annotated[IdentityService, Depends(identity_service)]


def _callback_url(base: str) -> str:
    return f"{base}{_STATE_PATH}/google/callback"


def _enabled_base() -> str:
    base = public_base_url()
    if not (connect_enabled() and google_sign_in_configured() and session_configured() and base):
        raise problem(
            503, "connect_disabled", "Unavailable", "Connecting Google isn't set up on this server."
        )
    return base


async def _core_user_id(user: CurrentUser, identity: IdentityService) -> UUID | None:
    access = await identity.access_for(user)
    return access.profile.core_user_id if access.profile else None


def _back(result: str) -> RedirectResponse:
    response = RedirectResponse(
        f"{_RETURN_PATH}?{urlencode({'google': result})}", status.HTTP_303_SEE_OTHER
    )
    response.delete_cookie(STATE_COOKIE, path=_STATE_PATH)
    return response


def _view(connection: Connection | None) -> GoogleConnectionView:
    if connection is None:
        return GoogleConnectionView(enabled=connect_enabled(), connected=False)
    return GoogleConnectionView(
        enabled=connect_enabled(),
        connected=True,
        status=connection.status,
        email=connection.mailbox,
        issue=connection.issue,
        connected_at=connection.connected_at,
    )


@router.get(
    "/google",
    operation_id="getGoogleConnection",
    response_model=GoogleConnectionView,
    response_model_by_alias=True,
)
async def get_google_connection(
    user: CurrentUser, identity: Identity, service: Service
) -> GoogleConnectionView:
    core_user_id = await _core_user_id(user, identity)
    if core_user_id is None:
        return GoogleConnectionView(enabled=connect_enabled(), connected=False)
    return _view(await service.status(core_user_id))


@router.delete("/google", operation_id="disconnectGoogle", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_google(user: CurrentUser, identity: Identity, service: Service) -> Response:
    core_user_id = await _core_user_id(user, identity)
    if core_user_id is not None:
        await service.disconnect(core_user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/google/start", include_in_schema=False)
async def start_google_connect(user: CurrentUser, identity: Identity) -> Response:
    base = _enabled_base()
    if await _core_user_id(user, identity) is None:
        # Without a core row there is nothing to attach the connection to.
        return _back("no_account")
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    response = RedirectResponse(
        google_connect_url(
            state=state,
            nonce=nonce,
            redirect_uri=_callback_url(base),
            scopes=(GMAIL_READONLY, CALENDAR_READONLY),
        )
    )
    response.set_cookie(
        STATE_COOKIE,
        f"{state}|{nonce}",
        max_age=600,
        path=_STATE_PATH,
        httponly=True,
        secure=cookie_secure(),
        samesite="lax",
    )
    return response


@router.get("/google/callback", include_in_schema=False)
async def google_connect_callback(
    request: Request,
    user: CurrentUser,
    identity: Identity,
    service: Service,
    code: str | None = None,
    state: str | None = None,
    error: str | None = Query(default=None),
) -> Response:
    base = _enabled_base()
    if error is not None:
        return _back("denied")
    saved_state, _, nonce = (request.cookies.get(STATE_COOKIE) or "").partition("|")
    if not code or not state or not saved_state or not secrets.compare_digest(state, saved_state):
        return _back("expired")
    core_user_id = await _core_user_id(user, identity)
    if core_user_id is None:
        return _back("no_account")

    async def is_same_person(email: str) -> bool:
        member = await identity.sign_in(email)
        return member is not None and member.id == user.id

    try:
        await service.connect(
            core_user_id,
            code=code,
            redirect_uri=_callback_url(base),
            nonce=nonce,
            is_same_person=is_same_person,
        )
    except ConnectRefused as refused:
        return _back(refused.reason.value)
    except GoogleSignInError:
        return _back(RefusalReason.FAILED.value)
    except Exception:
        # A browser redirect must land on /profile, not on a raw 500 from Secrets Manager or SQL.
        logger.exception("google_connect_failed")
        return _back(RefusalReason.FAILED.value)
    return _back("connected")
