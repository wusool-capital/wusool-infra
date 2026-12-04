"""The organization and person look-ups against a real database: live rows, search, paging."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Organization, Person
from app.modules.crm.domain.roles import InvalidCursorError
from app.modules.crm.persistence.lookups_repository import PostgresLookupsRepository


@pytest.fixture
async def repo(db_session: AsyncSession) -> AsyncIterator[PostgresLookupsRepository]:
    for attio_id, name in [("o0", "Alpha Capital"), ("o1", "Beta Partners"), ("o2", "Gamma Fund")]:
        db_session.add(Organization(attio_id=attio_id, name=name, domains=[f"{attio_id}.com"]))
    db_session.add(Organization(attio_id="gone", name="Zeta", removed_at=datetime.now(UTC)))
    await db_session.flush()
    db_session.add_all(
        [
            Person(attio_id="p0", name="Rania Haddad", company_attio_id="o0", email=["r@a.com"]),
            Person(attio_id="p1", name="Rania Nour", company_attio_id="o1", email=[]),
            Person(attio_id="p2", name="Omar Said", company_attio_id="o2", email=[]),
            Person(attio_id="p3", name="Rania Old", removed_at=datetime.now(UTC)),
        ]
    )
    await db_session.flush()
    yield PostgresLookupsRepository(
        async_sessionmaker(
            bind=db_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
    )


async def test_organizations_list_live_rows_by_name_with_keyset_paging(
    repo: PostgresLookupsRepository,
) -> None:
    first = await repo.organizations("", None, 2)
    second = await repo.organizations("", first.next_cursor, 2)

    assert [row.name for row in first.rows] == ["Alpha Capital", "Beta Partners"]
    assert first.rows[0].website == "o0.com"
    assert first.next_cursor is not None
    assert [row.name for row in second.rows] == ["Gamma Fund"]
    assert second.next_cursor is None


async def test_every_word_of_a_search_must_match_a_name(repo: PostgresLookupsRepository) -> None:
    capital = await repo.organizations("capital", None, 10)
    both_words = await repo.organizations("alpha capital", None, 10)
    no_match = await repo.organizations("capital fund", None, 10)

    assert [row.name for row in capital.rows] == ["Alpha Capital"]
    assert [row.name for row in both_words.rows] == ["Alpha Capital"]
    assert no_match.rows == ()


async def test_people_skip_removed_rows_and_carry_their_company_and_first_email(
    repo: PostgresLookupsRepository,
) -> None:
    page = await repo.people("rania", None, 10)

    assert [(p.name, p.org, p.email) for p in page.rows] == [
        ("Rania Haddad", "Alpha Capital", "r@a.com"),
        ("Rania Nour", "Beta Partners", None),
    ]


async def test_people_page_with_a_cursor(repo: PostgresLookupsRepository) -> None:
    first = await repo.people("rania", None, 1)
    second = await repo.people("rania", first.next_cursor, 1)

    assert [p.name for p in first.rows] == ["Rania Haddad"]
    assert [p.name for p in second.rows] == ["Rania Nour"]
    assert second.next_cursor is None


async def test_a_malformed_cursor_is_refused(repo: PostgresLookupsRepository) -> None:
    with pytest.raises(InvalidCursorError):
        await repo.organizations("", "not-a-cursor", 10)
