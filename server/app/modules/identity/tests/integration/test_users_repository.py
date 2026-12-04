from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import User
from app.modules.identity.persistence.users_repository import PostgresUsersRepository


async def test_sign_in_matches_email_case_insensitively_and_skips_inactive_people(
    db_session: AsyncSession,
) -> None:
    db_session.add(User(attio_id="u1", name="Jules", email="Jules@WusoolCapital.com", active=True))
    db_session.add(User(attio_id="u2", name="Gone", email="gone@wusoolcapital.com", active=False))
    await db_session.flush()
    repo = PostgresUsersRepository(
        async_sessionmaker(
            bind=db_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
    )

    jules = await repo.member_by_email("jules@wusoolcapital.com")

    assert jules is not None
    assert (jules.id, jules.email) == ("u1", "jules@wusoolcapital.com")
    assert await repo.member_by_email("gone@wusoolcapital.com") is None
    assert await repo.member_by_email("nobody@wusoolcapital.com") is None
