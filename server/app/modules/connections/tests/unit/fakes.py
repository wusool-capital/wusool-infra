"""In-memory stand-ins for the connection ports."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.modules.connections.domain.connection import (
    DELEGATED_SECRET,
    Connection,
    ConnectionStatus,
    Grant,
)
from app.modules.connections.domain.errors import GrantRefused

CORE_ID = UUID("00000000-0000-0000-0000-000000000001")
SCOPES = frozenset({"gmail", "calendar"})


@dataclass
class FakeStore:
    rows: dict[UUID, Connection] = field(default_factory=dict)

    async def live_for_user(self, core_user_id: UUID) -> Connection | None:
        return self.rows.get(core_user_id)

    async def live_for_mailbox(self, mailbox: str) -> Connection | None:
        return next((c for c in self.rows.values() if c.mailbox == mailbox), None)

    async def connected_mailboxes(self) -> tuple[str, ...]:
        return tuple(
            c.mailbox
            for c in self.rows.values()
            if c.status is ConnectionStatus.CONNECTED and not c.is_delegated
        )

    async def upsert(
        self, core_user_id: UUID, mailbox: str, secret_arn: str, scopes: str
    ) -> Connection:
        connection = Connection(
            uuid4(), core_user_id, mailbox, secret_arn, ConnectionStatus.CONNECTED, None,
            datetime(2026, 12, 5, tzinfo=UTC),
        )  # fmt: skip
        self.rows[core_user_id] = connection
        return connection

    async def ensure_delegated(self, core_user_id: UUID, mailbox: str) -> Connection:
        live = self.rows.get(core_user_id)
        if live is not None:
            return live
        return await self.upsert(core_user_id, mailbox, DELEGATED_SECRET, "")

    async def revoke(self, core_user_id: UUID) -> None:
        self.rows.pop(core_user_id, None)

    async def mark_needs_attention(self, mailbox: str, issue: str) -> None:
        for key, c in self.rows.items():
            if c.mailbox == mailbox:
                self.rows[key] = Connection(
                    c.id, c.core_user_id, c.mailbox, c.secret_arn,
                    ConnectionStatus.NEEDS_ATTENTION, issue, c.connected_at,
                )  # fmt: skip


@dataclass
class FakeUsers:
    by_email: dict[str, UUID] = field(default_factory=dict)

    async def core_user_id(self, email: str) -> UUID | None:
        return self.by_email.get(email)


@dataclass
class FakeVault:
    secrets: dict[str, str] = field(default_factory=dict)

    async def put(self, core_user_id: UUID, refresh_token: str) -> str:
        arn = f"arn:secret:{core_user_id}"
        self.secrets[arn] = refresh_token
        return arn

    async def get(self, secret_arn: str) -> str | None:
        return self.secrets.get(secret_arn)

    async def delete(self, secret_arn: str) -> None:
        self.secrets.pop(secret_arn, None)


@dataclass
class FakeOAuth:
    grant: Grant = Grant("jules@wusoolcapital.com", "refresh-1", SCOPES)
    refuse: bool = False
    revoked: list[str] = field(default_factory=list)

    async def exchange(self, code: str, redirect_uri: str, nonce: str) -> Grant:
        if self.refuse:
            raise GrantRefused("refused")
        return self.grant

    async def revoke(self, refresh_token: str) -> None:
        self.revoked.append(refresh_token)
