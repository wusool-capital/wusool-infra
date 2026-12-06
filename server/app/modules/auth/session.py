"""The Engine's signed session cookie after a Google sign-in.

Stateless: a restart or deploy never signs anyone out. It names who signed in and
until when; whether that person is still allowed is checked on every request.
"""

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


class _LoginClaims(_Claims):
    challenge: str = Field(min_length=1)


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


def _decode(token: str, audience: str) -> dict[str, object] | None:
    if not session_configured():
        return None
    try:
        return jwt.decode(
            token,
            _secret(),
            algorithms=[_ALGORITHM],
            audience=audience,
            options={"require": ["exp", "sub", "aud"]},
        )
    except jwt.PyJWTError:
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
    claims = _decode(token, SCRIBE_AUDIENCE)
    if claims is None:
        return None
    try:
        email = _Claims.model_validate(claims).sub
    except ValidationError:
        return None
    expires = claims.get("exp")
    if not isinstance(expires, int):
        return None
    return ScribeSession(token=token, email=email, expires_at=datetime.fromtimestamp(expires, UTC))


def issue_login_code(email: str, code_challenge: str, *, now: datetime | None = None) -> str:
    expires = (now or datetime.now(UTC)) + timedelta(seconds=_LOGIN_CODE_SECONDS)
    claims: dict[str, str | datetime] = {
        "sub": email.lower(),
        "aud": _LOGIN_AUDIENCE,
        "challenge": code_challenge,
        "exp": expires,
    }
    return jwt.encode(claims, _secret(), _ALGORITHM)


def read_login_code(code: str) -> LoginCode | None:
    claims = _decode(code, _LOGIN_AUDIENCE)
    if claims is None:
        return None
    try:
        parsed = _LoginClaims.model_validate(claims)
    except ValidationError:
        return None
    return LoginCode(email=parsed.sub, code_challenge=parsed.challenge)
