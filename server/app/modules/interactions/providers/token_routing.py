"""Which Google token a mailbox is read with."""

from collections.abc import Collection

from app.modules.google_workspace import TokenSource


class RoutedTokenSource:
    """Listed mailboxes may fall back to delegation; everyone else needs their own grant."""

    def __init__(
        self, listed: Collection[str], listed_source: TokenSource, own_source: TokenSource
    ) -> None:
        self._listed = frozenset(listed)
        self._listed_source = listed_source
        self._own_source = own_source

    async def token(self, mailbox: str) -> str:
        return await (self._listed_source if mailbox in self._listed else self._own_source).token(
            mailbox
        )
