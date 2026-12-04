"""Profiles, roles, events and idempotency claims against a real database.

Every test runs in the `db_session` transaction, which is rolled back at teardown.
"""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.identity import Idempotent, WriteContext
from app.modules.identity.application.service import IdentityService
from app.modules.identity.domain.errors import StaleProfileError
from app.modules.identity.domain.idempotency import Replay
from app.modules.identity.domain.profile import ProfileChanges
from app.modules.identity.domain.user import SignedInUser
from app.modules.identity.persistence.idempotency_repository import PostgresIdempotencyRepository
from app.modules.identity.persistence.profiles_repository import (
    PostgresProfilesReader,
    PostgresProfileWriter,
)
from app.modules.identity.persistence.users_repository import PostgresUsersRepository

JULES = SignedInUser(id="attio-jules", name="Jules", email="jules@wusoolcapital.com")


@pytest.fixture
def sessionmaker(db_session: AsyncSession) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=db_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )


@pytest.fixture
async def core_user(db_session: AsyncSession) -> AsyncIterator[UUID]:
    user_id = (
        await db_session.execute(
            text(
                """
                INSERT INTO core.users (attio_workspace_member_id, email, full_name, title,
                                        whatsapp, time_zone)
                VALUES ('attio-jules', 'jules@wusoolcapital.com', 'Jules Doe', 'Partner',
                        '+971501234567', 'Asia/Dubai')
                RETURNING id
                """
            )
        )
    ).scalar_one()
    yield user_id


def _unit(db_session: AsyncSession, core_user_id: UUID | None) -> WriteContext:
    return WriteContext(
        user=JULES,
        core_user_id=core_user_id,
        session=db_session,
        correlation_id=uuid4(),
        profiles=PostgresProfileWriter(db_session),
    )


async def _seed_role(db_session: AsyncSession, user_id: UUID) -> None:
    await db_session.execute(
        text("INSERT INTO ref.roles (code, label, description) VALUES ('analyst', 'Analyst', 'x')")
    )
    await db_session.execute(
        text("INSERT INTO ref.permissions (code, description) VALUES ('profile.edit_own', 'x')")
    )
    await db_session.execute(
        text(
            "INSERT INTO ref.role_permissions (role_code, permission_code) "
            "VALUES ('analyst', 'profile.edit_own')"
        )
    )
    await db_session.execute(
        text("INSERT INTO core.user_roles (user_id, role_code) VALUES (:user, 'analyst')"),
        {"user": user_id},
    )


async def test_the_profile_is_matched_by_member_id_or_email_with_roles_and_permissions(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], core_user: UUID
) -> None:
    await _seed_role(db_session, core_user)
    reader = PostgresProfilesReader(sessionmaker)

    by_member = await reader.find(JULES)
    by_email = await reader.find(
        SignedInUser(id="unknown", name="J", email="Jules@WusoolCapital.com")
    )

    assert by_member is not None and by_email is not None
    assert by_member.core_user_id == by_email.core_user_id == core_user
    assert (by_member.full_name, by_member.roles) == ("Jules Doe", ("analyst",))
    assert await reader.permission_codes(core_user) == frozenset({"profile.edit_own"})


async def test_a_profile_patch_writes_the_row_and_records_a_changed_fields_event(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], core_user: UUID
) -> None:
    reader = PostgresProfilesReader(sessionmaker)
    service = IdentityService(PostgresUsersRepository(sessionmaker), reader)
    current = await reader.find(JULES)
    assert current is not None

    updated = await service.update_profile(
        _unit(db_session, core_user),
        ProfileChanges(sent=frozenset({"title"}), title="CEO"),
        if_match=current.etag,
    )

    assert updated.title == "CEO"
    stored = (
        await db_session.execute(
            text("SELECT title FROM core.users WHERE id = :id"), {"id": core_user}
        )
    ).scalar_one()
    assert stored == "CEO"
    event = (
        await db_session.execute(
            text(
                """
                SELECT actor_kind, actor_user_id, detail->'changed_fields'
                FROM audit.events WHERE event_type = 'user.profile_updated'
                """
            )
        )
    ).one()
    assert (event[0], event[1]) == ("user", core_user)
    assert event[2] == ["title"]


async def test_a_stale_if_match_writes_nothing(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], core_user: UUID
) -> None:
    reader = PostgresProfilesReader(sessionmaker)
    service = IdentityService(PostgresUsersRepository(sessionmaker), reader)

    with pytest.raises(StaleProfileError):
        await service.update_profile(
            _unit(db_session, core_user),
            ProfileChanges(sent=frozenset({"title"}), title="CEO"),
            if_match="1999-01-01T00:00:00+00:00",
        )

    stored = (
        await db_session.execute(
            text("SELECT title FROM core.users WHERE id = :id"), {"id": core_user}
        )
    ).scalar_one()
    assert stored == "Partner"


async def test_an_event_without_a_core_row_is_a_system_event_with_no_email(
    db_session: AsyncSession,
) -> None:
    await _unit(db_session, None).record("user.logged_out", "Signed out")

    row = (
        await db_session.execute(
            text(
                "SELECT actor_kind, summary FROM audit.events WHERE event_type = 'user.logged_out'"
            )
        )
    ).one()
    assert row[0] == "system"
    assert "attio-jules" in row[1]
    assert "@" not in row[1]


async def test_a_repeat_replays_the_first_created_resource_and_status(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], core_user: UUID
) -> None:
    repo = PostgresIdempotencyRepository(sessionmaker)
    key = "attio-jules:k1"

    assert (await repo.claim(key, "buyer_role.create")).state == "claimed"
    assert (await repo.claim(key, "buyer_role.create")).state == "in_progress"
    await _unit(db_session, core_user).record_resource(
        event_type="buyer_role.created",
        summary="Buyer role created",
        resource="buyer_role",
        resource_id="b-1",
        response_status=201,
        idempotency=Idempotent(key=key, replay=None),
    )

    replayed = await repo.claim(key, "buyer_role.create")
    mismatched = await repo.claim(key, "seller_role.create")

    assert replayed.state == "replay"
    assert replayed.replay == Replay(resource="buyer_role", resource_id="b-1", response_status=201)
    assert mismatched.state == "scope_mismatch"


async def test_releasing_an_incomplete_claim_lets_the_client_retry(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    repo = PostgresIdempotencyRepository(sessionmaker)
    key = "attio-jules:k2"
    assert (await repo.claim(key, "buyer_role.create")).state == "claimed"

    await repo.release(key)

    assert (await repo.claim(key, "buyer_role.create")).state == "claimed"


async def test_a_claim_left_by_a_crashed_request_is_taken_over_after_five_minutes(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    repo = PostgresIdempotencyRepository(sessionmaker)
    stuck, recent = "attio-jules:stuck", "attio-jules:recent"
    await db_session.execute(
        text(
            "INSERT INTO audit.idempotency_keys (key, scope, created_at) VALUES "
            "(:stuck, 'buyer_role.create', now() - interval '6 minutes'), "
            "(:recent, 'buyer_role.create', now() - interval '1 minute')"
        ),
        {"stuck": stuck, "recent": recent},
    )

    assert (await repo.claim(stuck, "buyer_role.create")).state == "claimed"
    assert (await repo.claim(stuck, "buyer_role.create")).state == "in_progress"
    assert (await repo.claim(recent, "buyer_role.create")).state == "in_progress"
