"""Why a connection could not be made."""

from app.modules.connections.domain.connection import RefusalReason


class GrantRefused(Exception):
    """Google would not exchange the code, or the token is not one we admit."""


class ConnectRefused(Exception):
    def __init__(self, reason: RefusalReason) -> None:
        super().__init__(reason.value)
        self.reason = reason
