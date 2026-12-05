"""`/api/v1/auth/*`: Sign in with Google for the Engine, then the signed session cookie.

Hidden from the OpenAPI spec: the browser follows these redirects, no client calls them.
"""

import logging
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.modules.auth import (
    SESSION_COOKIE,
    GoogleSignInError,
    cookie_secure,
    google_authorize_url,
    google_identity_from_code,
    google_sign_in_configured,
    issue_session,
    public_base_url,
    session_configured,
    session_max_age,
)
from app.modules.identity.api.dependencies import Service
from app.modules.utilities.api.problems import problem

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", include_in_schema=False)

_STATE_COOKIE = "engine_signin"
_STATE_PATH = "/api/v1/auth"
_HOME = "/"
# The one page the Worker serves without a session, so a refusal can be shown.
SIGNED_OUT = "/signed-out"


def _callback_url(base: str) -> str:
    return f"{base}{_STATE_PATH}/google/callback"


def _safe_next(path: str | None) -> str:
    # Only paths inside the app: anything else could bounce people to another site.
    # Browsers drop tabs and newlines, so "/\t/evil.com" would become "//evil.com".
    if (
        path
        and path.startswith("/")
        and not any(ord(char) < 0x20 or ord(char) == 0x7F for char in path)
        and "\\" not in path
        and not path.startswith("//")
        and path != "/api"
        and not path.startswith("/api/")
    ):
        return path
    return _HOME


@dataclass(frozen=True)
class _SignInState:
    state: str
    nonce: str
    next_path: str


def _read_state(raw: str) -> _SignInState:
    parts = raw.split("|", 2)
    return _SignInState(*parts) if len(parts) == 3 else _SignInState("", "", "")


def _fail(reason: str) -> RedirectResponse:
    response = RedirectResponse(
        f"{SIGNED_OUT}?{urlencode({'reason': reason})}", status.HTTP_303_SEE_OTHER
    )
    response.delete_cookie(_STATE_COOKIE, path=_STATE_PATH)
    return response


def _enabled_base() -> str:
    base = public_base_url()
    if not (google_sign_in_configured() and session_configured() and base):
        raise problem(
            503,
            "google_disabled",
            "Unavailable",
            "Sign in with Google isn't set up on this server.",
        )
    return base


@router.get("/google/login")
async def google_login(next_path: str | None = Query(default=None, alias="next")) -> Response:
    base = _enabled_base()
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    response = RedirectResponse(
        google_authorize_url(state=state, nonce=nonce, redirect_uri=_callback_url(base))
    )
    # Lax: Google's redirect back is a top-level GET, which still carries it.
    response.set_cookie(
        _STATE_COOKIE,
        f"{state}|{nonce}|{_safe_next(next_path)}",
        max_age=600,
        path=_STATE_PATH,
        httponly=True,
        secure=cookie_secure(),
        samesite="lax",
    )
    return response


@router.get("/google/callback")
async def google_callback(
    request: Request,
    service: Service,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> Response:
    base = _enabled_base()
    if error is not None:
        return _fail("denied")
    saved = _read_state(request.cookies.get(_STATE_COOKIE) or "")
    if not code or not state or not saved.state or not secrets.compare_digest(state, saved.state):
        return _fail("expired")
    try:
        identity = await google_identity_from_code(
            code, redirect_uri=_callback_url(base), nonce=saved.nonce
        )
    except GoogleSignInError as exc:
        logger.warning("google_sign_in_failed reason=%s", exc)
        return _fail("failed")
    if await service.sign_in(identity.email) is None:
        return _fail("unknown_user")
    response = RedirectResponse(_safe_next(saved.next_path), status.HTTP_303_SEE_OTHER)
    response.set_cookie(
        SESSION_COOKIE,
        issue_session(identity.email),
        max_age=session_max_age(),
        path="/",
        httponly=True,
        secure=cookie_secure(),
        samesite="lax",
    )
    response.delete_cookie(_STATE_COOKIE, path=_STATE_PATH)
    return response
