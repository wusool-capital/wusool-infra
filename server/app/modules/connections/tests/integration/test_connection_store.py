"""`PostgresConnectionStore` against the real schema. Skipped where `comms` is not migrated."""

import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.connections.domain.connection import DELEGATED_SECRET
from app.modules.connections.persistence.connection_store import PostgresConnectionStore
from app.modules.connections.persistence.database import get_sessionmaker


@pytest.fixture
async def user() -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], uuid.UUID, str]]:
    email = f"it-{uuid.uuid4().hex[:8]}@wusoolcapital.com"
    try:
        maker = get_sessionmaker()
        async with maker() as session, session.begin():
            exists = await session.execute(text("SELECT to_regclass('comms.user_connections')"))
            if exists.scalar() is None:
                pytest.skip("the comms schema is not migrated here")
            user_id = (
                await session.execute(
                    text(
                        "INSERT INTO core.users (email, full_name) "
                        "VALUES (:e, 'It Test') RETURNING id"
                    ),
                    {"e": email},
                )
            ).scalar_one()
    except pytest.skip.Exception:
        raise
    except Exception as exc:
        pytest.skip(f"database not reachable: {exc}")
    yield maker, user_id, email
    async with maker() as session, session.begin():
        await session.execute(
            text("DELETE FROM comms.user_connections WHERE user_id = :u"), {"u": user_id}
        )
        await session.execute(text("DELETE FROM core.users WHERE id = :u"), {"u": user_id})


async def test_disconnecting_and_connecting_again_keeps_the_same_connection_id(
    user: tuple[async_sessionmaker[AsyncSession], uuid.UUID, str],
) -> None:
    maker, user_id, email = user
    store = PostgresConnectionStore(maker)

    first = await store.upsert(user_id, email, "arn:one", "gmail calendar")
    await store.revoke(user_id)
    assert await store.live_for_user(user_id) is None
    second = await store.upsert(user_id, email, "arn:two", "gmail calendar")

    assert second.id == first.id
    assert second.secret_arn == "arn:two"


async def test_a_delegated_row_is_taken_over_by_connecting_and_returns_after_disconnecting(
    user: tuple[async_sessionmaker[AsyncSession], uuid.UUID, str],
) -> None:
    maker, user_id, email = user
    store = PostgresConnectionStore(maker)

    delegated = await store.ensure_delegated(user_id, email)
    connected = await store.upsert(user_id, email, "arn:own", "gmail calendar")
    await store.revoke(user_id)
    back = await store.ensure_delegated(user_id, email)

    assert delegated.secret_arn == DELEGATED_SECRET
    assert connected.id == delegated.id == back.id
    assert back.is_delegated
    assert await store.connected_mailboxes() == ()
