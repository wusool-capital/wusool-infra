"""`/desktop/connections/google`: Scribe connects a person's Gmail and Calendar.

Scribe holds a session, the browser does not, so `start` hands the browser a short single-use
ticket. `begin` and `callback` are browser pages, hidden from the OpenAPI spec.
"""

import html
import logging
import secrets
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse

from app.modules.auth import (
    CONNECT_STATE_SECONDS,
    GoogleSignInError,
    google_connect_url,
    google_sign_in_configured,
    issue_connect_state,
    issue_connect_ticket,
    read_connect_state,
    read_connect_ticket,
    scribe_public_base_url,
    session_configured,
)
from app.modules.connections.api.schemas import DesktopConnectStart, DesktopGoogleConnection
from app.modules.connections.application.service import ConnectionService
from app.modules.connections.bootstrap import (
    GOOGLE_REQUESTED_SCOPES,
    connect_enabled,
    connection_service,
)
from app.modules.connections.domain.connection import RefusalReason
from app.modules.connections.domain.errors import ConnectRefused
from app.modules.identity import IdentityService, ScribeUser, SignedInUser, identity_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/desktop/connections/google", tags=["desktop"])

STATE_COOKIE = "scribe_connect"
_STATE_PATH = "/desktop/connections"

Service = Annotated[ConnectionService, Depends(connection_service)]
Identity = Annotated[IdentityService, Depends(identity_service)]

_MESSAGES: dict[str, tuple[str, str]] = {
    "connected": (
        "Google Calendar connected",
        "Google Calendar connected. You can return to Scribe.",
    ),
    "denied": ("Not connected", "You didn't allow access in Google. Try Connect again in Scribe."),
    "expired": ("Link expired", "This link has expired. Start again from Connect in Scribe."),
    RefusalReason.WRONG_ACCOUNT.value: (
        "Wrong Google account",
        "That Google account isn't the one you signed in to Scribe with. Try again with it.",
    ),
    RefusalReason.SCOPES_MISSING.value: (
        "Access not granted",
        "Scribe needs both Gmail and Calendar access. Try again and leave both ticked.",
    ),
    "no_account": (
        "No Wusool account",
        "Your account isn't set up for connections yet. Ask the tech team to add you.",
    ),
    RefusalReason.FAILED.value: (
        "Something went wrong",
        "Google Calendar couldn't be connected. Try again from Scribe in a moment.",
    ),
    "unavailable": ("Not available", "Connecting Google isn't set up on this server."),
}


def _base_or_none() -> str | None:
    base = scribe_public_base_url()
    if connect_enabled() and google_sign_in_configured() and session_configured() and base:
        return base
    return None


def _callback_url(base: str) -> str:
    return f"{base}{_STATE_PATH}/google/callback"


def _page(result: str) -> HTMLResponse:
    title, message = _MESSAGES.get(result, _MESSAGES[RefusalReason.FAILED.value])
    body = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title></head>"
        "<body style='font-family:-apple-system,sans-serif;max-width:32rem;margin:15vh auto;"
        "padding:0 1.5rem;color:#111'>"
        f"<h1 style='font-size:1.4rem'>{html.escape(title)}</h1>"
        f"<p>{html.escape(message)}</p></body></html>"
    )
    response = HTMLResponse(body, status_code=200 if result == "connected" else 400)
    response.delete_cookie(STATE_COOKIE, path=_STATE_PATH)
    return response


async def _core_user_id(user: SignedInUser, identity: IdentityService) -> UUID | None:
    access = await identity.access_for(user)
    return access.profile.core_user_id if access.profile else None


@router.get("")
async def get_desktop_google_connection(
    user: ScribeUser, identity: Identity, service: Service
) -> DesktopGoogleConnection:
    if not connect_enabled():
        return DesktopGoogleConnection(enabled=False, connected=False)
    core_user_id = await _core_user_id(user, identity)
    connection = await service.status(core_user_id) if core_user_id else None
    if connection is None:
        return DesktopGoogleConnection(enabled=True, connected=False)
    return DesktopGoogleConnection(
        enabled=True,
        connected=True,
        status=connection.status,
        email=connection.mailbox,
        issue=connection.issue,
    )


@router.post("/start")
async def start_desktop_google_connect(user: ScribeUser, identity: Identity) -> DesktopConnectStart:
    base = _base_or_none()
    if base is None:
        raise HTTPException(status_code=503, detail={"code": "connect_disabled"})
    # Without a core row there is nothing to attach the connection to.
    if await _core_user_id(user, identity) is None:
        raise HTTPException(status_code=409, detail={"code": "no_account"})
    ticket = issue_connect_ticket(user.email)
    return DesktopConnectStart(
        url=f"{base}{_STATE_PATH}/google/begin?{urlencode({'ticket': ticket})}"
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_desktop_google(
    user: ScribeUser, identity: Identity, service: Service
) -> Response:
    core_user_id = await _core_user_id(user, identity)
    if core_user_id is not None:
        await service.disconnect(core_user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/begin", include_in_schema=False)
async def begin_desktop_google_connect(ticket: str = Query(max_length=4096)) -> Response:
    base = _base_or_none()
    if base is None:
        return _page("unavailable")
    email = read_connect_ticket(ticket)
    if email is None:
        return _page("expired")
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    response = RedirectResponse(
        google_connect_url(
            state=state,
            nonce=nonce,
            redirect_uri=_callback_url(base),
            scopes=GOOGLE_REQUESTED_SCOPES,
        )
    )
    response.set_cookie(
        STATE_COOKIE,
        issue_connect_state(email, state, nonce),
        max_age=CONNECT_STATE_SECONDS,
        path=_STATE_PATH,
        httponly=True,
        secure=base.startswith("https://"),
        samesite="lax",
    )
    return response


@router.get("/callback", include_in_schema=False)
async def desktop_google_connect_callback(
    request: Request,
    identity: Identity,
    service: Service,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> Response:
    base = _base_or_none()
    if base is None:
        return _page("unavailable")
    if error is not None:
        return _page("denied")
    saved = read_connect_state(request.cookies.get(STATE_COOKIE) or "")
    if saved is None or not code or not state or not secrets.compare_digest(state, saved.state):
        return _page("expired")
    user = await identity.sign_in(saved.email)
    if user is None:
        return _page("no_account")
    core_user_id = await _core_user_id(user, identity)
    if core_user_id is None:
        return _page("no_account")

    async def is_same_person(email: str) -> bool:
        member = await identity.sign_in(email)
        return member is not None and member.id == user.id

    try:
        await service.connect(
            core_user_id,
            code=code,
            redirect_uri=_callback_url(base),
            nonce=saved.nonce,
            is_same_person=is_same_person,
        )
    except ConnectRefused as refused:
        return _page(refused.reason.value)
    except GoogleSignInError:
        return _page(RefusalReason.FAILED.value)
    except Exception:
        # A browser page must show a sentence, never a raw 500 from Secrets Manager or SQL.
        logger.exception("scribe_google_connect_failed")
        return _page(RefusalReason.FAILED.value)
    return _page("connected")
