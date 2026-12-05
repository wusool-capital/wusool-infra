"""The backfill against the real public and core schemas: report rolls back, write
writes once, and a second write adds no rows and no events. Skips without a database.
"""

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Organization
from app.modules.ddl_commands.scripts import core_backfill as backfill


def _item(**kwargs: Any) -> dict[str, Any]:
    return {"active_until": None, **kwargs}


def _org_record(attio_id: str, name: str) -> dict[str, Any]:
    return {
        "id": {"record_id": attio_id},
        "values": {
            "name": [_item(value=name)],
            "domains": [_item(value="zephyr-backfill-azm184.com")],
        },
    }


class _NoAttio:
    """Notes are not selected in these tests, so Attio is never called."""

    async def post(self, path: str, json_body: dict[str, Any]) -> dict[str, Any]:
        raise AssertionError(f"unexpected Attio call {path}")


async def _count(session: AsyncSession, sql: str, **params: str) -> int:
    return (await session.execute(text(sql), params)).scalar_one()


async def _seed_org(session: AsyncSession, *, removed: bool = False) -> str:
    attio_id = f"org-{uuid.uuid4()}"
    session.add(
        Organization(
            attio_id=attio_id,
            name="Zephyr Backfill",
            raw_attio=_org_record(attio_id, "Zephyr Backfill"),
        )
    )
    await session.flush()
    if removed:
        await session.execute(
            text("UPDATE organizations SET removed_at = now() WHERE attio_id = :id"),
            {"id": attio_id},
        )
    await session.commit()
    return attio_id


async def _run(session: AsyncSession, mode: backfill.Mode, run_id: str) -> backfill.RunResult:
    result = backfill.RunResult(run_id=run_id, mode=mode)
    await backfill.run_backfill(
        session,
        backfill.build_areas(_NoAttio(), result),  # type: ignore[arg-type]
        selected=("organizations",),
        mode=mode,
        run_id=run_id,
        result=result,
    )
    return result


_CORE_ORG = "SELECT count(*) FROM core.organizations WHERE attio_record_id = :id"
_EVENTS = "SELECT count(*) FROM audit.events WHERE idempotency_key LIKE :key"


async def test_report_mode_writes_nothing(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        attio_id = await _seed_org(session)
        result = await _run(session, "report", "run-report")
        assert result.counts["organizations:read"] >= 1
        assert await _count(session, _CORE_ORG, id=attio_id) == 0


async def test_write_mode_writes_once_and_a_rerun_adds_nothing(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        attio_id = await _seed_org(session)
        first = str(uuid.uuid4())
        await _run(session, "write", first)
        assert await _count(session, _CORE_ORG, id=attio_id) == 1
        assert await _count(session, _EVENTS, key=f"backfill:{first}:%") >= 1
        domain = await _count(
            session,
            "SELECT count(*) FROM core.organization_domains d JOIN core.organizations o "
            "ON o.id = d.organization_id WHERE o.attio_record_id = :id",
            id=attio_id,
        )
        assert domain == 1
        raw = await _count(
            session,
            "SELECT count(*) FROM audit.raw_inputs WHERE source = 'backfill' "
            "AND external_id = :key",
            key=f"attio:{attio_id}",
        )
        assert raw == 1

        second = str(uuid.uuid4())
        await _run(session, "write", second)
        assert await _count(session, _CORE_ORG, id=attio_id) == 1
        assert await _count(session, _EVENTS, key=f"backfill:{second}:%") == 0


async def test_a_row_removed_in_public_is_removed_in_core(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with db_sessionmaker() as session:
        attio_id = await _seed_org(session, removed=True)
        await _run(session, "write", str(uuid.uuid4()))
        removed = await _count(
            session,
            "SELECT count(*) FROM core.organizations WHERE attio_record_id = :id "
            "AND removed_at IS NOT NULL",
            id=attio_id,
        )
        assert removed == 1
