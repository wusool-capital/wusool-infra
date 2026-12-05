"""A saved connection score lands on the public row and, with the dual write on, in core.

Runs on one rolled-back connection as wusool_app, so nothing persists.
"""

import uuid
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.crm import CoreOrganization, MirrorEvent, core_mirror
from app.modules.crm.config import get_settings as get_crm_settings
from app.modules.interactions.config import get_settings
from app.modules.interactions.domain.attio_fields import AttioObject
from app.modules.interactions.persistence.score_store import SqlAlchemyScoreStore
from app.modules.utilities.persistence.engine import get_engine
from tests.app_role import act_as_app_role


@pytest.fixture
def dual_write_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # The crm settings are cached, so the flag only counts after a cache clear.
    monkeypatch.setenv("CRM_CORE_DUAL_WRITE", "true")
    get_crm_settings.cache_clear()
    yield
    get_crm_settings.cache_clear()


@pytest.fixture
async def rolled_back_sessionmaker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = get_engine(get_settings().database_url)
    try:
        conn = await engine.connect()
    except Exception as exc:
        pytest.skip(f"database not reachable: {exc}")
    trans = await conn.begin()
    await act_as_app_role(conn)
    try:
        yield async_sessionmaker(bind=conn, join_transaction_mode="create_savepoint")
    finally:
        await trans.rollback()
        await conn.close()


async def test_a_saved_score_reaches_public_and_core(
    rolled_back_sessionmaker: async_sessionmaker[AsyncSession], dual_write_on: None
) -> None:
    org = f"org-{uuid.uuid4()}"
    async with rolled_back_sessionmaker() as session, session.begin():
        await session.execute(
            text("INSERT INTO organizations (attio_id, name) VALUES (:k, 'Scored')"), {"k": org}
        )
        await core_mirror(
            session, MirrorEvent(actor_kind="system", source="system")
        ).upsert_organization(CoreOrganization(attio_record_id=org, name="Scored"))

    await SqlAlchemyScoreStore(rolled_back_sessionmaker).save(
        AttioObject.ORGANIZATIONS, {org: Decimal("61.25")}
    )

    async with rolled_back_sessionmaker() as session:
        row = (
            await session.execute(
                text(
                    "SELECT p.connection_strength_score, s.connection_strength_score "
                    "FROM organizations p "
                    "JOIN core.organizations o ON o.attio_record_id = p.attio_id "
                    "JOIN core.organization_interaction_stats s ON s.organization_id = o.id "
                    "WHERE p.attio_id = :k"
                ),
                {"k": org},
            )
        ).one()
    assert tuple(row) == (Decimal("61.25"), Decimal("61.25"))
