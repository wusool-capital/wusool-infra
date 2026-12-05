"""The 1:1 interaction-stats rows beside their parent, diffed column by column.

The stats tables have no capture trigger, so a changed column is recorded here the way
the trigger would: one `record_changes` row per column, keyed on the parent id. A new
row needs no change rows, because its event already covers the insert.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

type StatsValue = str | datetime | UUID | Decimal | None


@dataclass(frozen=True, kw_only=True)
class StatsWrite:
    """One stats row for a parent. `key` is the parent id column and the primary key."""

    table: str
    key: str
    columns: dict[str, StatsValue]


@dataclass(frozen=True, kw_only=True)
class StatsPlan:
    write: StatsWrite
    parent_id: UUID
    current: dict[str, StatsValue] | None

    @property
    def changed_columns(self) -> tuple[str, ...]:
        if self.current is None:
            return ()
        return tuple(c for c, v in self.write.columns.items() if self.current[c] != v)

    @property
    def changed(self) -> bool:
        return self.current is None or bool(self.changed_columns)


async def plan_stats(session: AsyncSession, write: StatsWrite, parent_id: UUID) -> StatsPlan:
    columns = ", ".join(write.columns)
    row = (
        (
            await session.execute(
                text(f"SELECT {columns} FROM {write.table} WHERE {write.key} = :parent"),
                {"parent": parent_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    return StatsPlan(
        write=write,
        parent_id=parent_id,
        current=None if row is None else dict(row),
    )


def _text(value: StatsValue) -> str | None:
    return None if value is None else str(value)


async def apply_stats(session: AsyncSession, plan: StatsPlan, *, event_id: UUID) -> None:
    """Upserts the row and records each changed column under the parent's event."""
    if not plan.changed:
        return
    write = plan.write
    previous = plan.current or {}
    for column in plan.changed_columns:
        await session.execute(
            text(
                "INSERT INTO audit.record_changes "
                "(event_id, table_name, record_id, field_code, old_value, new_value) "
                "VALUES (:event_id, :table_name, :record_id, :field_code, :old, :new) "
                "ON CONFLICT DO NOTHING"
            ),
            {
                "event_id": event_id,
                "table_name": write.table,
                "record_id": plan.parent_id,
                "field_code": column,
                "old": _text(previous.get(column)),
                "new": _text(write.columns[column]),
            },
        )
    names = ", ".join(write.columns)
    binds = ", ".join(f":{name}" for name in write.columns)
    updates = ", ".join(f"{name} = excluded.{name}" for name in write.columns)
    await session.execute(
        text(
            f"INSERT INTO {write.table} ({write.key}, {names}, computed_at) "
            f"VALUES (:parent, {binds}, now()) "
            f"ON CONFLICT ({write.key}) DO UPDATE SET {updates}, computed_at = now()"
        ),
        {"parent": plan.parent_id, **write.columns},
    )
