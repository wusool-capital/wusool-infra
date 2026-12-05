"""A person's Google connection and the consent behind it."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

# Stands in for a token ARN while a mailbox is read through domain-wide delegation.
DELEGATED_SECRET = "delegated"


class ConnectionStatus(StrEnum):
    CONNECTED = "connected"
    NEEDS_ATTENTION = "needs_attention"
    REVOKED = "revoked"


class RefusalReason(StrEnum):
    # The person left Gmail or Calendar unticked on Google's consent screen.
    SCOPES_MISSING = "scopes_missing"
    # They picked a Google account that is not their own.
    WRONG_ACCOUNT = "wrong_account"
    FAILED = "failed"


@dataclass(frozen=True)
class Connection:
    id: UUID
    core_user_id: UUID
    mailbox: str
    secret_arn: str
    status: ConnectionStatus
    issue: str | None
    connected_at: datetime

    @property
    def is_delegated(self) -> bool:
        return self.secret_arn == DELEGATED_SECRET


@dataclass(frozen=True)
class Grant:
    email: str
    refresh_token: str
    scopes: frozenset[str]
