"""wusool_app holds DELETE on every engine table the app deletes from.

The engine schemas grant DELETE per table (engine 0001), so a new delete needs a
migration grant. This reads the targets from the source, so a path no other test
exercises is still covered. Needs a migrated Postgres (`DATABASE_URL`); skips otherwise.
"""

import re
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.crm.persistence import core_links

_APP_ROOT = Path(__file__).resolve().parents[4]
_ENGINE_SCHEMAS = (
    "ref|core|intake|market|comms|outreach|work|docs|dataroom|firm|audit|usage|analytics"
)
_DELETE_TARGET = re.compile(rf"DELETE\s+FROM\s+((?:{_ENGINE_SCHEMAS})\.[a-z_]+)")


def _deleted_tables() -> set[str]:
    tables: set[str] = set()
    for source in _APP_ROOT.rglob("*.py"):
        if "tests" in source.parts:
            continue
        tables.update(_DELETE_TARGET.findall(source.read_text()))
    # Link sets are replaced through `DELETE FROM {spec.junction}`, which no regex sees.
    tables.update(
        spec.junction for spec in vars(core_links).values() if isinstance(spec, core_links.LinkSpec)
    )
    return tables


def test_the_scan_finds_the_known_deletes() -> None:
    assert {
        "core.person_emails",
        "core.person_roles",
        "audit.idempotency_keys",
    } <= _deleted_tables()


async def test_app_role_may_delete_from_every_table_the_app_deletes_from(
    db_session: AsyncSession,
) -> None:
    missing: list[str] = []
    for table in sorted(_deleted_tables()):
        granted = await db_session.execute(
            text("SELECT has_table_privilege('wusool_app', :t, 'DELETE')"), {"t": table}
        )
        if not granted.scalar_one():
            missing.append(table)
    assert missing == []
