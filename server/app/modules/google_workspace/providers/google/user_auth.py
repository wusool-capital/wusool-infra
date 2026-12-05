"""User-delegated access: a person's own refresh token traded for a short-lived access token.

`FallbackTokenSource` keeps domain-wide delegation for mailboxes whose owner
hasn't connected yet, so the move to per-person consent can go one mailbox at a time.
"""

import asyncio
import time
from collections import defaultdict
from collections.abc import Callable

import httpx
from pydantic import BaseModel, ConfigDict

from app.modules.google_workspace.application.errors import NotConnected
from app.modules.google_workspace.application.ports.refresh_tokens import RefreshTokenStore
from app.modules.google_workspace.application.ports.token_source import TokenSource
from app.modules.google_workspace.providers.google.auth import GoogleAuthError

_TOKEN_URI = "https://oauth2.googleapis.com/token"
_REFRESH_MARGIN_S = 60


class _Issued(BaseModel):
    model_config = ConfigDict(extra="ignore")

    access_token: str
    expires_in: int


class _Refusal(BaseModel):
    model_config = ConfigDict(extra="ignore")

    error: str


class UserTokenSource:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        store: RefreshTokenStore,
        http: httpx.AsyncClient,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._store = store
        self._http = http
        self._clock = clock
        self._cache: dict[str, tuple[str, float]] = {}
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def token(self, mailbox: str) -> str:
        # Per mailbox, so one slow Google call never holds up the others.
        async with self._locks[mailbox]:
            cached = self._cache.get(mailbox)
            if cached and cached[1] - _REFRESH_MARGIN_S > self._clock():
                return cached[0]
            refresh = await self._store.refresh_token(mailbox)
            if refresh is None:
                raise NotConnected(mailbox)
            issued = await self._exchange(mailbox, refresh)
            self._cache[mailbox] = (issued.access_token, self._clock() + issued.expires_in)
            return issued.access_token

    async def _exchange(self, mailbox: str, refresh: str) -> _Issued:
        try:
            response = await self._http.post(
                _TOKEN_URI,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh,
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
            )
        except httpx.HTTPError as exc:
            raise GoogleAuthError(f"Google token call failed for {mailbox}") from exc
        if response.status_code == 200:
            try:
                return _Issued.model_validate_json(response.content)
            except ValueError as exc:
                raise GoogleAuthError(f"Google sent an unreadable token for {mailbox}") from exc
        if _error_code(response) == "invalid_grant":
            # Revoked, expired or password-changed: only the person can fix it.
            self._cache.pop(mailbox, None)
            await self._store.mark_needs_attention(mailbox)
            raise NotConnected(mailbox)
        raise GoogleAuthError(f"Google refused a token for {mailbox}: HTTP {response.status_code}")


def _error_code(response: httpx.Response) -> str | None:
    try:
        return _Refusal.model_validate_json(response.content).error
    except ValueError:
        return None


class FallbackTokenSource:
    def __init__(self, preferred: TokenSource, fallback: TokenSource) -> None:
        self._preferred = preferred
        self._fallback = fallback

    async def token(self, mailbox: str) -> str:
        try:
            return await self._preferred.token(mailbox)
        except NotConnected:
            return await self._fallback.token(mailbox)
