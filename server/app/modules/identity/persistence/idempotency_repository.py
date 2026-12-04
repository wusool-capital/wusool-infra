"""`audit.idempotency_keys` claims, and the first result a repeat replays."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.identity.domain.idempotency import IdempotencyClaim, Replay

_CLAIM = text(
    """
    INSERT INTO audit.idempotency_keys (key, scope) VALUES (:key, :scope)
    ON CONFLICT (key) DO NOTHING
    RETURNING key
    """
)
# A claim never completed by then was lost to a crash; Cloudflare gives up on a request after 100 s.
_STALE_AFTER_SECONDS = 300
_TAKE_OVER = text(
    """
    UPDATE audit.idempotency_keys SET scope = :scope, created_at = now()
    WHERE key = :key AND response_status IS NULL
      AND created_at < now() - make_interval(secs => :stale_after)
    RETURNING key
    """
)
_STATE = text("SELECT scope, response_status FROM audit.idempotency_keys WHERE key = :key")
_REPLAY = text(
    """
    SELECT detail->>'resource' AS resource,
           detail->>'resource_id' AS resource_id,
           (detail->>'response_status')::int AS response_status
    FROM audit.events
    WHERE idempotency_key = :key AND detail->>'kind' = 'resource'
    """
)
_RELEASE = text("DELETE FROM audit.idempotency_keys WHERE key = :key AND response_status IS NULL")
_COMPLETE = text("UPDATE audit.idempotency_keys SET response_status = :status WHERE key = :key")


class PostgresIdempotencyRepository:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def claim(self, key: str, scope: str) -> IdempotencyClaim:
        async with self._sessionmaker() as session, session.begin():
            if (await session.execute(_CLAIM, {"key": key, "scope": scope})).first() is not None:
                return IdempotencyClaim(state="claimed")
            taken = await session.execute(
                _TAKE_OVER, {"key": key, "scope": scope, "stale_after": _STALE_AFTER_SECONDS}
            )
            if taken.first() is not None:
                return IdempotencyClaim(state="claimed")
            state = (await session.execute(_STATE, {"key": key})).one_or_none()
            if state is None or state.response_status is None:
                return IdempotencyClaim(state="in_progress")
            if state.scope != scope:
                return IdempotencyClaim(state="scope_mismatch")
            stored = (await session.execute(_REPLAY, {"key": key})).one()
        return IdempotencyClaim(
            state="replay",
            replay=Replay(
                resource=stored.resource,
                resource_id=stored.resource_id,
                response_status=stored.response_status,
            ),
        )

    async def release(self, key: str) -> None:
        async with self._sessionmaker() as session, session.begin():
            await session.execute(_RELEASE, {"key": key})


async def complete_claim(session: AsyncSession, key: str, response_status: int) -> None:
    """Mark the claim done inside the write's transaction, with its event."""
    await session.execute(_COMPLETE, {"key": key, "status": response_status})
