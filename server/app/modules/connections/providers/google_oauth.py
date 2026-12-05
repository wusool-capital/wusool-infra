"""Google's code exchange and token revocation, over `auth` and httpx."""

import logging

import httpx

from app.modules.auth import GoogleSignInError, google_grant_from_code
from app.modules.connections.domain.connection import Grant
from app.modules.connections.domain.errors import GrantRefused

logger = logging.getLogger(__name__)

_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
_TIMEOUT_SECONDS = 10.0


class GoogleOAuth:
    async def exchange(self, code: str, redirect_uri: str, nonce: str) -> Grant:
        try:
            grant = await google_grant_from_code(code, redirect_uri=redirect_uri, nonce=nonce)
        except GoogleSignInError as exc:
            raise GrantRefused(str(exc)) from exc
        return Grant(grant.email, grant.refresh_token, grant.scopes)

    async def revoke(self, refresh_token: str) -> None:
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
                await client.post(_REVOKE_URL, data={"token": refresh_token})
        except httpx.HTTPError:
            # The token is deleted from our side regardless; the person can also revoke in Google.
            logger.warning("google_revoke_failed")
