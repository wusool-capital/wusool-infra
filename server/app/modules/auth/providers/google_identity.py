"""Sign in with Google (OpenID Connect), limited to one Workspace domain.

The Toolkit exchanges the code itself and checks Google's signed ID token: its
signature, audience, issuer, expiry, nonce, verified email and hosted domain.
Callers pass their own `redirect_uri`, since each sign-in flow has its own callback.
"""

import asyncio
import logging
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt
from pydantic import BaseModel, ConfigDict, ValidationError

from app.modules.auth.config import get_google_sign_in_settings

logger = logging.getLogger(__name__)

_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class GoogleIdentity:
    email: str
    sub: str
    name: str | None


class GoogleSignInError(Exception):
    """Google refused the sign-in, or the token is not one we admit."""


@dataclass(frozen=True)
class GoogleGrant:
    """A person's consent to read their mail and calendar, with the long-lived token."""

    email: str
    refresh_token: str
    scopes: frozenset[str]


class _TokenReply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id_token: str
    refresh_token: str | None = None
    # Space-separated; the person can untick scopes on Google's consent screen.
    scope: str = ""


class _IdClaims(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sub: str
    email: str
    email_verified: bool = False
    hd: str | None = None
    name: str | None = None
    nonce: str | None = None


def google_sign_in_configured() -> bool:
    settings = get_google_sign_in_settings()
    return bool(settings.google_oauth_client_id and settings.google_oauth_client_secret)


def google_authorize_url(
    *, state: str, nonce: str, redirect_uri: str, domain_hint: bool = True
) -> str:
    settings = get_google_sign_in_settings()
    params = {
        "response_type": "code",
        "scope": "openid email profile",
        "client_id": settings.google_oauth_client_id or "",
        "redirect_uri": redirect_uri,
        "state": state,
        "nonce": nonce,
        "prompt": "select_account",
    }
    if domain_hint:
        # A hint only: the token's own `hd` claim is what is checked.
        params["hd"] = settings.google_hosted_domain
    return f"{_AUTHORIZE_URL}?{urlencode(params)}"


@lru_cache
def _key_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(_CERTS_URL, cache_keys=True)


def google_connect_url(
    *, state: str, nonce: str, redirect_uri: str, scopes: tuple[str, ...]
) -> str:
    settings = get_google_sign_in_settings()
    params = {
        "response_type": "code",
        "scope": " ".join(("openid", "email", *scopes)),
        "client_id": settings.google_oauth_client_id or "",
        "redirect_uri": redirect_uri,
        "state": state,
        "nonce": nonce,
        "hd": settings.google_hosted_domain,
        # Google returns a refresh token only on a first grant, unless consent is asked again.
        "access_type": "offline",
        "prompt": "consent",
    }
    return f"{_AUTHORIZE_URL}?{urlencode(params)}"


async def _exchange_code(code: str, redirect_uri: str) -> _TokenReply:
    settings = get_google_sign_in_settings()
    secret = settings.google_oauth_client_secret
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": settings.google_oauth_client_id or "",
        "client_secret": secret.get_secret_value() if secret else "",
    }
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            response = await client.post(_TOKEN_URL, data=form)
        response.raise_for_status()
        return _TokenReply.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as exc:
        raise GoogleSignInError("the code could not be exchanged") from exc


def _verify(id_token: str, nonce: str, also_admit: frozenset[str] = frozenset()) -> GoogleIdentity:
    settings = get_google_sign_in_settings()
    try:
        key = _key_client().get_signing_key_from_jwt(id_token)
        decoded = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=settings.google_oauth_client_id,
            issuer=list(_ISSUERS),
            options={"require": ["exp", "iss", "aud"]},
        )
        claims = _IdClaims.model_validate(decoded)
    except (jwt.PyJWTError, ValidationError) as exc:
        raise GoogleSignInError(str(exc)) from exc
    if claims.nonce != nonce:
        raise GoogleSignInError("the nonce does not match this sign-in")
    if not claims.email_verified:
        raise GoogleSignInError("the email is not verified")
    domain = settings.google_hosted_domain.lower()
    email = claims.email.lower()
    # `hd` is absent for personal Gmail accounts, so a missing one is refused too.
    in_domain = (claims.hd or "").lower() == domain and email.endswith(f"@{domain}")
    if not in_domain and email not in also_admit:
        raise GoogleSignInError("the account is not in the allowed domain")
    return GoogleIdentity(email=email, sub=claims.sub, name=claims.name)


async def google_identity_from_code(
    code: str, *, redirect_uri: str, nonce: str, also_admit: frozenset[str] = frozenset()
) -> GoogleIdentity:
    """`also_admit` names extra verified addresses outside the domain, for development only."""
    reply = await _exchange_code(code, redirect_uri)
    # PyJWKClient fetches keys with blocking I/O.
    return await asyncio.to_thread(_verify, reply.id_token, nonce, also_admit)


async def google_grant_from_code(code: str, *, redirect_uri: str, nonce: str) -> GoogleGrant:
    reply = await _exchange_code(code, redirect_uri)
    if not reply.refresh_token:
        raise GoogleSignInError("Google sent no refresh token")
    identity = await asyncio.to_thread(_verify, reply.id_token, nonce)
    return GoogleGrant(
        email=identity.email,
        refresh_token=reply.refresh_token,
        scopes=frozenset(reply.scope.split()),
    )
