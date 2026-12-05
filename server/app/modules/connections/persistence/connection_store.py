"""`comms.user_connections`, for the `google` connector only."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.connections.domain.connection import DELEGATED_SECRET, Connection, ConnectionStatus

_COLUMNS = "id, user_id, account_label, secret_arn, status, issue, connected_at"
_LIVE = "connector_code = 'google' AND revoked_at IS NULL"


class _Row(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    id: UUID
    user_id: UUID
    account_label: str
    secret_arn: str
    status: ConnectionStatus
    issue: str | None
    connected_at: datetime

    def to_domain(self) -> Connection:
        return Connection(
            id=self.id,
            core_user_id=self.user_id,
            mailbox=self.account_label.lower(),
            secret_arn=self.secret_arn,
            status=self.status,
            issue=self.issue,
            connected_at=self.connected_at,
        )


class PostgresConnectionStore:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def _one(self, sql: str, **params: UUID | str) -> Connection | None:
        async with self._sessionmaker() as session:
            row = (await session.execute(text(sql), params)).mappings().first()
        return _Row.model_validate(dict(row)).to_domain() if row else None

    async def live_for_user(self, core_user_id: UUID) -> Connection | None:
        return await self._one(
            f"SELECT {_COLUMNS} FROM comms.user_connections WHERE user_id = :uid AND {_LIVE}",
            uid=core_user_id,
        )

    async def live_for_mailbox(self, mailbox: str) -> Connection | None:
        return await self._one(
            f"SELECT {_COLUMNS} FROM comms.user_connections "
            f"WHERE lower(account_label) = :mailbox AND {_LIVE}",
            mailbox=mailbox,
        )

    async def connected_mailboxes(self) -> tuple[str, ...]:
        async with self._sessionmaker() as session:
            rows = await session.execute(
                text(
                    "SELECT lower(account_label) FROM comms.user_connections "
                    f"WHERE status = 'connected' AND secret_arn <> :delegated AND {_LIVE} "
                    "ORDER BY 1"
                ),
                {"delegated": DELEGATED_SECRET},
            )
        return tuple(r[0] for r in rows)

    async def upsert(
        self, core_user_id: UUID, mailbox: str, secret_arn: str, scopes: str
    ) -> Connection:
        params = {"uid": core_user_id, "mailbox": mailbox, "arn": secret_arn, "scopes": scopes}
        async with self._sessionmaker() as session, session.begin():
            # Update first, then insert: the live-row unique index is partial.
            updated = (
                (
                    await session.execute(
                        text(
                            "UPDATE comms.user_connections SET account_label = :mailbox, "
                            "secret_arn = :arn, scopes = :scopes, status = 'connected', "
                            "issue = NULL, connected_at = now() "
                            f"WHERE user_id = :uid AND {_LIVE} RETURNING {_COLUMNS}"
                        ),
                        params,
                    )
                )
                .mappings()
                .first()
            )
            # Connecting again after a disconnect brings the old row back, so rows filed under
            # its id stay with the person.
            revived = (
                None
                if updated
                else await _revive_latest(session, core_user_id, mailbox, secret_arn, scopes)
            )
            row = (
                updated
                or revived
                or (
                    (
                        await session.execute(
                            text(
                                "INSERT INTO comms.user_connections (user_id, connector_code, "
                                "account_label, secret_arn, scopes, status, connected_at) "
                                "VALUES (:uid, 'google', :mailbox, :arn, :scopes, "
                                f"'connected', now()) RETURNING {_COLUMNS}"
                            ),
                            params,
                        )
                    )
                    .mappings()
                    .one()
                )
            )
        return _Row.model_validate(dict(row)).to_domain()

    async def ensure_delegated(self, core_user_id: UUID, mailbox: str) -> Connection:
        params = {"uid": core_user_id, "mailbox": mailbox, "arn": DELEGATED_SECRET}
        live = await self.live_for_user(core_user_id)
        if live is not None:
            return live
        async with self._sessionmaker() as session, session.begin():
            revived = await _revive_latest(session, core_user_id, mailbox, DELEGATED_SECRET, "")
            row = revived or (
                (
                    await session.execute(
                        text(
                            "INSERT INTO comms.user_connections (user_id, connector_code, "
                            "account_label, secret_arn, scopes, status, connected_at) "
                            "VALUES (:uid, 'google', :mailbox, :arn, '', 'connected', now()) "
                            f"RETURNING {_COLUMNS}"
                        ),
                        params,
                    )
                )
                .mappings()
                .one()
            )
        return _Row.model_validate(dict(row)).to_domain()

    async def revoke(self, core_user_id: UUID) -> None:
        async with self._sessionmaker() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE comms.user_connections SET status = 'revoked', revoked_at = now() "
                    f"WHERE user_id = :uid AND {_LIVE}"
                ),
                {"uid": core_user_id},
            )

    async def mark_needs_attention(self, mailbox: str, issue: str) -> None:
        async with self._sessionmaker() as session, session.begin():
            await session.execute(
                text(
                    "UPDATE comms.user_connections SET status = 'needs_attention', "
                    f"issue = :issue WHERE lower(account_label) = :mailbox AND {_LIVE}"
                ),
                {"mailbox": mailbox, "issue": issue},
            )


async def _revive_latest(
    session: AsyncSession, core_user_id: UUID, mailbox: str, secret_arn: str, scopes: str
) -> RowMapping | None:
    """Makes the person's most recent revoked row live again with the given mailbox and token."""
    return (
        (
            await session.execute(
                text(
                    "UPDATE comms.user_connections SET account_label = :mailbox, "
                    "secret_arn = :arn, scopes = :scopes, status = 'connected', issue = NULL, "
                    "connected_at = now(), revoked_at = NULL WHERE id = (SELECT id FROM "
                    "comms.user_connections WHERE user_id = :uid AND connector_code = 'google' "
                    "AND revoked_at IS NOT NULL ORDER BY connected_at DESC LIMIT 1) "
                    f"RETURNING {_COLUMNS}"
                ),
                {"uid": core_user_id, "mailbox": mailbox, "arn": secret_arn, "scopes": scopes},
            )
        )
        .mappings()
        .first()
    )
