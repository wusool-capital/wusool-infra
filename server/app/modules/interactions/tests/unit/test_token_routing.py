import pytest

from app.modules.google_workspace import NotConnected
from app.modules.interactions.providers.token_routing import RoutedTokenSource


class _Source:
    def __init__(self, name: str, *, connected: bool = True) -> None:
        self._name = name
        self._connected = connected

    async def token(self, mailbox: str) -> str:
        if not self._connected:
            raise NotConnected(mailbox)
        return f"{self._name}:{mailbox}"


async def test_a_listed_mailbox_uses_the_fallback_chain() -> None:
    routed = RoutedTokenSource({"a@x.com"}, _Source("listed"), _Source("own"))

    assert await routed.token("a@x.com") == "listed:a@x.com"


async def test_an_unlisted_mailbox_uses_only_its_own_grant() -> None:
    routed = RoutedTokenSource({"a@x.com"}, _Source("listed"), _Source("own"))

    assert await routed.token("b@x.com") == "own:b@x.com"


async def test_an_unlisted_mailbox_without_a_grant_is_not_connected() -> None:
    routed = RoutedTokenSource({"a@x.com"}, _Source("listed"), _Source("own", connected=False))

    with pytest.raises(NotConnected):
        await routed.token("b@x.com")


def test_without_delegation_every_mailbox_needs_its_own_grant() -> None:
    from app.modules.interactions.bootstrap import _token_source

    own = _Source("own")

    assert _token_source(["a@x.com"], None, None) is None
    assert isinstance(_token_source(["a@x.com"], None, own), RoutedTokenSource)
    assert _token_source(["a@x.com"], own, None) is own
