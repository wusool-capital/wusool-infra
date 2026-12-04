"""Role fields only the core tables hold reach the role reads; without a core row the
read keeps today's defaults."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import BuyerRole, Organization, SellerRole
from app.modules.crm.domain.roles import BuyerFilters, SellerFilters
from app.modules.crm.persistence.roles_repository import PostgresRolesRepository


def _repo(session: AsyncSession) -> PostgresRolesRepository:
    return PostgresRolesRepository(
        async_sessionmaker(
            bind=session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
    )


async def _core_org(session: AsyncSession, attio_id: str) -> UUID:
    result = await session.execute(
        text(
            "INSERT INTO core.organizations (attio_record_id, name) VALUES (:id, 'Acme') "
            "RETURNING id"
        ),
        {"id": attio_id},
    )
    return result.scalar_one()


async def test_buyer_reads_do_not_contact_and_type_from_core(db_session: AsyncSession) -> None:
    db_session.add(Organization(attio_id="org-x1", name="Acme"))
    await db_session.flush()
    role = BuyerRole(org_attio_id="org-x1", legacy_entry_id="entry-b1", is_active=True)
    plain = BuyerRole(org_attio_id="org-x1", legacy_entry_id="entry-b2", is_active=True)
    db_session.add_all([role, plain])
    await db_session.flush()
    org_id = await _core_org(db_session, "org-x1")
    await db_session.execute(
        text(
            "INSERT INTO core.buyer_roles (attio_entry_id, organization_id, do_not_contact) "
            "VALUES ('entry-b1', :org, true)"
        ),
        {"org": org_id},
    )
    await db_session.execute(
        text(
            "INSERT INTO ref.organization_types (code, label) "
            "VALUES ('family_office', 'Family office')"
        )
    )
    await db_session.execute(
        text("INSERT INTO core.organization_types VALUES (:org, 'family_office')"),
        {"org": org_id},
    )

    found = await _repo(db_session).buyer(str(role.id))
    without_core = await _repo(db_session).buyer(str(plain.id))
    page = await _repo(db_session).buyers_page(BuyerFilters(), None, 10)

    assert found is not None and (found.do_not_contact, found.type) == (True, "Family office")
    assert without_core is not None
    assert (without_core.do_not_contact, without_core.type) == (False, None)
    by_id = {row.id: row for row in page.rows}
    assert by_id[str(role.id)].do_not_contact is True


async def test_seller_reads_its_latest_core_note(db_session: AsyncSession) -> None:
    db_session.add(Organization(attio_id="org-x2", name="Smile"))
    await db_session.flush()
    role = SellerRole(org_attio_id="org-x2", legacy_entry_id="entry-s1", is_active=True)
    db_session.add(role)
    await db_session.flush()
    org_id = await _core_org(db_session, "org-x2")
    await db_session.execute(
        text(
            """
            WITH sr AS (
              INSERT INTO core.seller_roles (attio_entry_id, organization_id)
              VALUES ('entry-s1', :org) RETURNING id)
            INSERT INTO core.notes (note_type, seller_role_id, content, noted_at)
            SELECT 'manual', sr.id, body, at FROM sr,
              (VALUES ('older', now() - interval '1 day'), ('latest', now())) AS v(body, at)
            """
        ),
        {"org": org_id},
    )

    found = await _repo(db_session).seller(str(role.id))
    page = await _repo(db_session).sellers_page(SellerFilters(), None, 10)

    assert found is not None and found.notes == "latest"
    assert {row.id: row.notes for row in page.rows}[str(role.id)] == "latest"
