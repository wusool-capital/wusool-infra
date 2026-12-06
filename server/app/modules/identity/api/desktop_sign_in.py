"""`/desktop/auth/*`: Scribe's Google sign-in, an RFC 8252 loopback redirect with PKCE."""

import base64
import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlencode

import jwt
from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, ValidationError

from app.modules.auth import (
    GoogleSignInError,
    ScribeSession,
    get_google_sign_in_settings,
    google_authorize_url,
    google_identity_from_code,
    google_sign_in_configured,
    issue_login_code,
    issue_scribe_session,
    read_login_code,
    read_scribe_session,
    scribe_public_base_url,
    scribe_session_lifetime,
    session_configured,
)
from app.modules.identity.api.dependencies import (
    SCRIBE_SESSION_HEADER,
    ScribeUser,
    Service,
    sign_in_required,
)
from app.modules.identity.api.desktop_schemas import (
    DesktopSessionView,
    DesktopTokenRequest,
    DesktopUserView,
)
from app.modules.identity.domain.user import SignedInUser

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/desktop/auth", tags=["desktop"])

_STATE_COOKIE = "scribe_signin"
_STATE_PATH = "/desktop/auth"
_STATE_AUDIENCE = "scribe-signin"
_STATE_SECONDS = 600
_APP_STATE_PATTERN = r"^[A-Za-z0-9_-]{16,128}$"
_CHALLENGE_PATTERN = r"^[A-Za-z0-9_-]{43,128}$"

_EXPIRED_PAGE = (
    "<!doctype html><title>Scribe sign-in</title>"
    "<p>This sign-in has expired. Start again from Scribe.</p>"
)


class _SignInState(BaseModel):
    state: str
    nonce: str
    port: int
    app_state: str
    challenge: str


def _secret() -> str:
    secret = get_google_sign_in_settings().engine_session_secret
    return secret.get_secret_value() if secret else ""


def _callback_url(base: str) -> str:
    return f"{base}{_STATE_PATH}/google/callback"


def _enabled_base() -> str:
    base = scribe_public_base_url()
    if not (google_sign_in_configured() and session_configured() and base):
        raise HTTPException(status_code=503, detail={"code": "sign_in_unavailable"})
    return base


def _dev_emails() -> frozenset[str]:
    return get_google_sign_in_settings().dev_sign_in_emails


def _write_state(saved: _SignInState) -> str:
    expires = datetime.now(UTC) + timedelta(seconds=_STATE_SECONDS)
    return jwt.encode(
        {**saved.model_dump(), "aud": _STATE_AUDIENCE, "exp": expires}, _secret(), "HS256"
    )


def _read_state(raw: str | None) -> _SignInState | None:
    if not raw:
        return None
    try:
        claims = jwt.decode(raw, _secret(), algorithms=["HS256"], audience=_STATE_AUDIENCE)
        return _SignInState.model_validate(claims)
    except (jwt.PyJWTError, ValidationError):
        return None


def _to_scribe(saved: _SignInState, **params: str) -> RedirectResponse:
    # Only the loopback interface: a host from the request could send the code anywhere.
    query = urlencode({**params, "state": saved.app_state})
    response = RedirectResponse(
        f"http://127.0.0.1:{saved.port}/callback?{query}", status.HTTP_302_FOUND
    )
    response.delete_cookie(_STATE_COOKIE, path=_STATE_PATH)
    return response


def pkce_matches(code_verifier: str, code_challenge: str) -> bool:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return secrets.compare_digest(expected, code_challenge)


def _session_view(session: ScribeSession, user: SignedInUser) -> DesktopSessionView:
    return DesktopSessionView(
        session=session.token,
        expires_at=session.expires_at,
        user=DesktopUserView(name=user.name, email=user.email),
    )


@router.get("/google/start", include_in_schema=False)
async def google_start(
    port: Annotated[int, Query(ge=1024, le=65535)],
    state: Annotated[str, Query(pattern=_APP_STATE_PATTERN)],
    code_challenge: Annotated[str, Query(pattern=_CHALLENGE_PATTERN)],
) -> Response:
    base = _enabled_base()
    saved = _SignInState(
        state=secrets.token_urlsafe(24),
        nonce=secrets.token_urlsafe(24),
        port=port,
        app_state=state,
        challenge=code_challenge,
    )
    url = google_authorize_url(
        state=saved.state,
        nonce=saved.nonce,
        redirect_uri=_callback_url(base),
        # The domain hint would hide an allowlisted developer's personal account.
        domain_hint=not _dev_emails(),
    )
    response = RedirectResponse(url)
    response.set_cookie(
        _STATE_COOKIE,
        _write_state(saved),
        max_age=_STATE_SECONDS,
        path=_STATE_PATH,
        httponly=True,
        secure=base.startswith("https://"),
        samesite="lax",
    )
    return response


@router.get("/google/callback", include_in_schema=False)
async def google_callback(
    request: Request,
    service: Service,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> Response:
    base = _enabled_base()
    saved = _read_state(request.cookies.get(_STATE_COOKIE))
    if saved is None:
        return HTMLResponse(_EXPIRED_PAGE, status_code=400)
    if error is not None:
        return _to_scribe(saved, error="google_failed")
    if not code or not state or not secrets.compare_digest(state, saved.state):
        return _to_scribe(saved, error="expired")
    dev_emails = _dev_emails()
    try:
        identity = await google_identity_from_code(
            code, redirect_uri=_callback_url(base), nonce=saved.nonce, also_admit=dev_emails
        )
    except GoogleSignInError as exc:
        logger.warning("scribe_sign_in_failed reason=%s", exc)
        return _to_scribe(saved, error="google_failed")
    if await service.desktop_sign_in(identity.email, dev_emails) is None:
        return _to_scribe(saved, error="not_member")
    return _to_scribe(saved, code=issue_login_code(identity.email, saved.challenge))


@router.post("/token")
async def exchange_code(body: DesktopTokenRequest, service: Service) -> DesktopSessionView:
    login = read_login_code(body.code)
    if login is None or not pkce_matches(body.code_verifier, login.code_challenge):
        raise HTTPException(status_code=400, detail={"code": "invalid_code"})
    user = await service.desktop_sign_in(login.email, _dev_emails())
    if user is None:
        raise HTTPException(status_code=400, detail={"code": "invalid_code"})
    return _session_view(issue_scribe_session(login.email), user)


@router.post("/refresh")
async def refresh_session(
    user: ScribeUser,
    session: Annotated[str, Header(alias=SCRIBE_SESSION_HEADER)],
) -> DesktopSessionView:
    current = read_scribe_session(session)
    if current is None:
        raise sign_in_required()
    # Renewed past half-life, so daily use keeps the session alive indefinitely.
    if current.expires_at - datetime.now(UTC) < scribe_session_lifetime() / 2:
        current = issue_scribe_session(current.email)
    return _session_view(current, user)


@router.get("/me")
async def desktop_me(user: ScribeUser) -> DesktopUserView:
    return DesktopUserView(name=user.name, email=user.email)
