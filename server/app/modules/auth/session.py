"""The Engine's signed session cookie after a Google sign-in.

Stateless: a restart or deploy never signs anyone out. It names who signed in and
until when; whether that person is still allowed is checked on every request.
"""

import secrets
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.modules.auth.config import get_google_sign_in_settings

SESSION_COOKIE = "engine_session"
_ALGORITHM = "HS256"


class _Claims(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sub: str = Field(min_length=1)


def session_configured() -> bool:
    return get_google_sign_in_settings().engine_session_secret is not None


def public_base_url() -> str | None:
    url = get_google_sign_in_settings().engine_public_url
    return url.rstrip("/") if url else None


def cookie_secure() -> bool:
    return (public_base_url() or "").startswith("https://")


def session_max_age() -> int:
    return get_google_sign_in_settings().engine_session_hours * 3600


def issue_session(email: str, *, now: datetime | None = None) -> str:
    secret = get_google_sign_in_settings().engine_session_secret
    if secret is None:
        raise RuntimeError("engine_session_secret is not set")
    expires = (now or datetime.now(UTC)) + timedelta(seconds=session_max_age())
    claims: dict[str, str | datetime] = {"sub": email.lower(), "exp": expires}
    return jwt.encode(claims, secret.get_secret_value(), _ALGORITHM)


def read_session(token: str) -> str | None:
    """The signed-in email, or None for anything tampered with, malformed or expired."""
    secret = get_google_sign_in_settings().engine_session_secret
    if secret is None:
        return None
    try:
        claims = jwt.decode(
            token,
            secret.get_secret_value(),
            algorithms=[_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        return None
    try:
        return _Claims.model_validate(claims).sub
    except ValidationError:
        return None


# Separate audiences stop an Engine cookie, Scribe session or login code standing in for another.
SCRIBE_AUDIENCE = "scribe"
_LOGIN_AUDIENCE = "scribe-login"
_LOGIN_CODE_SECONDS = 60


@dataclass(frozen=True)
class ScribeSession:
    token: str
    email: str
    expires_at: datetime


@dataclass(frozen=True)
class LoginCode:
    email: str
    code_challenge: str


class _AudienceClaims(_Claims):
    exp: int


class _LoginClaims(_AudienceClaims):
    challenge: str = Field(min_length=1)
    jti: str = Field(min_length=16)


# One process serves the Toolkit, so an in-memory record is enough to make each code single-use.
_redeemed_codes: dict[str, int] = {}
_redeemed_lock = threading.Lock()


def _claim_once(jti: str, expires: int, now: int) -> bool:
    with _redeemed_lock:
        for stale in [code for code, exp in _redeemed_codes.items() if exp < now]:
            del _redeemed_codes[stale]
        if jti in _redeemed_codes:
            return False
        _redeemed_codes[jti] = expires
        return True


def scribe_session_lifetime() -> timedelta:
    return timedelta(days=get_google_sign_in_settings().scribe_session_days)


def scribe_public_base_url() -> str | None:
    url = get_google_sign_in_settings().scribe_public_url
    return url.rstrip("/") if url else None


def _secret() -> str:
    secret = get_google_sign_in_settings().engine_session_secret
    if secret is None:
        raise RuntimeError("engine_session_secret is not set")
    return secret.get_secret_value()


def _decode[ClaimsT: _AudienceClaims](
    token: str, audience: str, model: type[ClaimsT]
) -> ClaimsT | None:
    if not session_configured():
        return None
    try:
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=[_ALGORITHM],
            audience=audience,
            options={"require": ["exp", "sub", "aud"]},
        )
        return model.model_validate(claims)
    except (jwt.PyJWTError, ValidationError):
        return None


def issue_scribe_session(email: str, *, now: datetime | None = None) -> ScribeSession:
    expires = (now or datetime.now(UTC)) + scribe_session_lifetime()
    claims: dict[str, str | datetime] = {
        "sub": email.lower(),
        "aud": SCRIBE_AUDIENCE,
        "exp": expires,
    }
    token = jwt.encode(claims, _secret(), _ALGORITHM)
    return ScribeSession(
        token=token, email=email.lower(), expires_at=expires.replace(microsecond=0)
    )


def read_scribe_session(token: str) -> ScribeSession | None:
    """The session's email and expiry, or None for anything tampered with, malformed or expired."""
    claims = _decode(token, SCRIBE_AUDIENCE, _AudienceClaims)
    if claims is None:
        return None
    return ScribeSession(
        token=token, email=claims.sub, expires_at=datetime.fromtimestamp(claims.exp, UTC)
    )


def issue_login_code(email: str, code_challenge: str, *, now: datetime | None = None) -> str:
    expires = (now or datetime.now(UTC)) + timedelta(seconds=_LOGIN_CODE_SECONDS)
    claims: dict[str, str | datetime] = {
        "sub": email.lower(),
        "aud": _LOGIN_AUDIENCE,
        "challenge": code_challenge,
        "jti": secrets.token_urlsafe(16),
        "exp": expires,
    }
    return jwt.encode(claims, _secret(), _ALGORITHM)


def read_login_code(code: str, *, now: datetime | None = None) -> LoginCode | None:
    """The code's email and challenge, once: a second read of the same code returns None."""
    claims = _decode(code, _LOGIN_AUDIENCE, _LoginClaims)
    if claims is None:
        return None
    if not _claim_once(claims.jti, claims.exp, int((now or datetime.now(UTC)).timestamp())):
        return None
    return LoginCode(email=claims.sub, code_challenge=claims.challenge)


# Scribe opens Google Calendar consent in the browser, which carries no Scribe session.
_CONNECT_TICKET_AUDIENCE = "scribe-connect"
_CONNECT_TICKET_SECONDS = 300
_CONNECT_STATE_AUDIENCE = "scribe-connect-state"
CONNECT_STATE_SECONDS = 600


class _TicketClaims(_AudienceClaims):
    jti: str = Field(min_length=16)


class _ConnectStateClaims(_AudienceClaims):
    state: str = Field(min_length=16)
    nonce: str = Field(min_length=16)


@dataclass(frozen=True)
class ConnectState:
    email: str
    state: str
    nonce: str


def issue_connect_ticket(email: str, *, now: datetime | None = None) -> str:
    expires = (now or datetime.now(UTC)) + timedelta(seconds=_CONNECT_TICKET_SECONDS)
    claims: dict[str, str | datetime] = {
        "sub": email.lower(),
        "aud": _CONNECT_TICKET_AUDIENCE,
        "jti": secrets.token_urlsafe(16),
        "exp": expires,
    }
    return jwt.encode(claims, _secret(), _ALGORITHM)


def read_connect_ticket(ticket: str, *, now: datetime | None = None) -> str | None:
    """The ticket's email, once: a reopened or shared link is refused."""
    claims = _decode(ticket, _CONNECT_TICKET_AUDIENCE, _TicketClaims)
    if claims is None:
        return None
    if not _claim_once(claims.jti, claims.exp, int((now or datetime.now(UTC)).timestamp())):
        return None
    return claims.sub


def issue_connect_state(email: str, state: str, nonce: str) -> str:
    expires = datetime.now(UTC) + timedelta(seconds=CONNECT_STATE_SECONDS)
    claims: dict[str, str | datetime] = {
        "sub": email.lower(),
        "aud": _CONNECT_STATE_AUDIENCE,
        "state": state,
        "nonce": nonce,
        "exp": expires,
    }
    return jwt.encode(claims, _secret(), _ALGORITHM)


def read_connect_state(token: str) -> ConnectState | None:
    claims = _decode(token, _CONNECT_STATE_AUDIENCE, _ConnectStateClaims)
    if claims is None:
        return None
    return ConnectState(email=claims.sub, state=claims.state, nonce=claims.nonce)
