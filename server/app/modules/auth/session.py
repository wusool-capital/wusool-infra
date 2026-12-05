"""The Engine's signed session cookie after a Google sign-in.

Stateless: a restart or deploy never signs anyone out. It names who signed in and
until when; whether that person is still allowed is checked on every request.
"""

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
