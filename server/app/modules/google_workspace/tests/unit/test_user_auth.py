import httpx
import pytest

from app.modules.google_workspace.application.errors import NotConnected
from app.modules.google_workspace.providers.google.auth import GoogleAuthError
from app.modules.google_workspace.providers.google.user_auth import (
    FallbackTokenSource,
    UserTokenSource,
)


class _Store:
    def __init__(self, tokens: dict[str, str]) -> None:
        self.tokens = tokens
        self.flagged: list[str] = []

    async def refresh_token(self, mailbox: str) -> str | None:
        return self.tokens.get(mailbox)

    async def mark_needs_attention(self, mailbox: str) -> None:
        self.flagged.append(mailbox)


def _source(
    store: _Store, status: int = 200, body: str = '{"access_token":"at","expires_in":3600}'
) -> tuple[UserTokenSource, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, text=body)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return UserTokenSource("cid", "sec", store, http, clock=lambda: 1000.0), seen


async def test_trades_the_refresh_token_and_caches_the_access_token() -> None:
    source, seen = _source(_Store({"a@x.com": "rt"}))

    assert await source.token("a@x.com") == "at"
    assert await source.token("a@x.com") == "at"

    assert len(seen) == 1
    assert b"refresh_token=rt" in seen[0].content


async def test_an_unconnected_mailbox_is_not_connected() -> None:
    source, seen = _source(_Store({}))

    with pytest.raises(NotConnected):
        await source.token("a@x.com")
    assert seen == []


async def test_a_revoked_grant_flags_the_connection() -> None:
    store = _Store({"a@x.com": "rt"})
    source, _ = _source(store, 400, '{"error":"invalid_grant"}')

    with pytest.raises(NotConnected):
        await source.token("a@x.com")
    assert store.flagged == ["a@x.com"]


async def test_other_refusals_are_auth_errors_and_do_not_flag() -> None:
    store = _Store({"a@x.com": "rt"})
    source, _ = _source(store, 500, "oops")

    with pytest.raises(GoogleAuthError):
        await source.token("a@x.com")
    assert store.flagged == []


class _Fixed:
    def __init__(self, value: str) -> None:
        self.value = value

    async def token(self, mailbox: str) -> str:
        return self.value


async def test_fallback_uses_domain_wide_only_when_not_connected() -> None:
    connected, _ = _source(_Store({"a@x.com": "rt"}))
    fallback = FallbackTokenSource(connected, _Fixed("dwd"))

    assert await fallback.token("a@x.com") == "at"
    assert await fallback.token("b@x.com") == "dwd"
