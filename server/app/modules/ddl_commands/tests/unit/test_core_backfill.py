"""The backfill's guards, without a database: what is skipped, what stops the run."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.modules.crm import MirrorEntity, MirrorOutcome, MirrorTally, SkipCode, SkipReason
from app.modules.ddl_commands.scripts import core_backfill as backfill


class _Result:
    def __init__(self, value: object) -> None:
        self._value = value

    def scalar_one_or_none(self) -> object:
        return self._value


class _Session:
    """Answers the freshness query with a fixed `attio_synced_at`."""

    def __init__(self, synced: datetime | None) -> None:
        self._synced = synced

    async def execute(self, *_args: Any, **_kwargs: Any) -> _Result:
        return _Result(self._synced)


def _spec(name: str, written: list[str]) -> backfill.AreaSpec:
    async def read(_session: Any) -> list[backfill.SourceRow]:
        return []

    async def write(_mirror: Any, row: backfill.SourceRow) -> MirrorOutcome:
        written.append(row.key)
        return MirrorOutcome.WRITTEN

    return backfill.AreaSpec(
        name=name, read=read, write=write, freshness_sql="SELECT attio_synced_at"
    )


def _result() -> backfill.RunResult:
    return backfill.RunResult(run_id="run-1", mode="report")


async def test_a_row_without_a_payload_is_listed_and_never_written() -> None:
    written: list[str] = []
    result = _result()
    row = backfill.SourceRow(key="org-1", raw={})
    await backfill._move_row(
        _Session(None),  # type: ignore[arg-type]
        _spec("organizations", written),
        row,
        run_id="run-1",
        read_at=datetime.now(UTC),
        result=result,
    )
    assert written == []
    assert [u.reason for u in result.unplaced] == ["raw_attio_missing"]


async def test_an_inactive_duplicate_role_is_skipped() -> None:
    written: list[str] = []
    result = _result()
    row = backfill.SourceRow(key="entry-1", raw={"id": {}}, is_active=False)  # type: ignore[typeddict-item]
    await backfill._move_row(
        _Session(None),  # type: ignore[arg-type]
        _spec("seller_roles", written),
        row,
        run_id="run-1",
        read_at=datetime.now(UTC),
        result=result,
    )
    assert written == []
    assert [u.reason for u in result.unplaced] == ["inactive_duplicate_role"]


async def test_a_row_a_webhook_wrote_after_the_read_is_not_overwritten() -> None:
    written: list[str] = []
    result = _result()
    read_at = datetime.now(UTC)
    row = backfill.SourceRow(key="org-1", raw={"id": {}})  # type: ignore[typeddict-item]
    await backfill._move_row(
        _Session(read_at + timedelta(seconds=5)),  # type: ignore[arg-type]
        _spec("organizations", written),
        row,
        run_id="run-1",
        read_at=read_at,
        result=result,
    )
    assert written == []
    assert [u.reason for u in result.unplaced] == ["newer_in_core"]


def test_a_database_error_stops_the_run() -> None:
    tally = MirrorTally()
    tally.record(
        MirrorEntity.ORGANIZATION,
        MirrorOutcome.SKIPPED,
        SkipReason(code=SkipCode.DATABASE_ERROR),
    )
    with pytest.raises(backfill.BackfillAborted):
        backfill._fold(_result(), "organizations", "org-1", tally)


def test_other_skips_are_listed_with_an_action() -> None:
    tally = MirrorTally()
    tally.record(
        MirrorEntity.MANDATE, MirrorOutcome.SKIPPED, SkipReason(code=SkipCode.OWNER_MISSING)
    )
    tally.record(MirrorEntity.ORGANIZATION, MirrorOutcome.WRITTEN)
    result = _result()
    backfill._fold(result, "mandates", "deal-1", tally)
    assert [(u.reason, u.proposed_action) for u in result.unplaced] == [
        ("owner_missing", "Set the Deal Owner in Attio")
    ]
    assert result.counts["mandates:organization:written"] == 1


def test_parent_missing_proposes_creating_the_parent() -> None:
    assert "Create the missing parent" in backfill._action("parent_missing:seller_role")


def test_areas_must_be_known() -> None:
    args = backfill.parse_args(["--mode", "report", "--areas", "organizations,people"])
    assert args.mode == "report"
    assert args.areas == "organizations,people"
    assert args.from_batch == 1


class _AreaSession:
    """Counts rollbacks; answers `clock_timestamp()` for each area's read time."""

    def __init__(self) -> None:
        self.rollbacks = 0

    async def execute(self, *_args: Any, **_kwargs: Any) -> Any:
        class _Now:
            def scalar_one(self) -> datetime:
                return datetime.now(UTC)

        return _Now()

    async def rollback(self) -> None:
        self.rollbacks += 1

    async def commit(self) -> None:
        raise AssertionError("report mode must never commit")


def _empty_areas() -> dict[str, backfill.AreaSpec]:
    return {name: _spec(name, []) for name in ("organizations", "people", "mandates")}


async def _report(single_transaction: bool) -> int:
    session = _AreaSession()
    result = backfill.RunResult(
        run_id="run-1", mode="report", single_transaction=single_transaction
    )
    await backfill.run_backfill(
        session,  # type: ignore[arg-type]
        _empty_areas(),
        selected=("organizations", "people", "mandates"),
        mode="report",
        run_id="run-1",
        result=result,
    )
    return session.rollbacks


async def test_report_mode_rolls_back_after_every_area_so_locks_are_released() -> None:
    # One per area, plus the final safety rollback.
    assert await _report(single_transaction=False) == 4


async def test_single_transaction_report_rolls_back_once_at_the_end() -> None:
    assert await _report(single_transaction=True) == 1


def test_per_area_report_flags_parent_missing_as_possibly_spurious() -> None:
    result = backfill.RunResult(run_id="run-1", mode="report")
    backfill._unplace(result, "people", "person-1", "parent_missing:organization")
    assert "may clear in the write run" in result.unplaced[0].proposed_action

    single = backfill.RunResult(run_id="run-1", mode="report", single_transaction=True)
    backfill._unplace(single, "people", "person-1", "parent_missing:organization")
    assert "may clear" not in single.unplaced[0].proposed_action


def test_single_transaction_is_refused_in_write_mode() -> None:
    with pytest.raises(SystemExit):
        backfill.parse_args(["--mode", "write", "--single-transaction"])


def test_a_list_entry_parent_is_read_as_a_bare_id_or_an_object() -> None:
    assert backfill._parent_record_id({"parent_record_id": "org-1"}) == "org-1"  # type: ignore[typeddict-unknown-key]
    assert backfill._parent_record_id({"parent_record_id": {"record_id": "org-2"}}) == "org-2"  # type: ignore[typeddict-unknown-key]
    assert backfill._parent_record_id({}) == ""


def test_an_out_of_range_seller_score_is_emptied_and_listed() -> None:
    raw = {
        "id": {"entry_id": "entry-1"},
        "entry_values": {
            "repeat_revenue_pct": [{"active_until": None, "value": 3400000}],
            "gross_margin_pct": [{"active_until": None, "value": 42.5}],
        },
    }
    row = backfill.SourceRow(key="entry-1", raw=raw, org_attio_id="org-1")  # type: ignore[arg-type]
    params, reasons = backfill._seller_params(row)
    assert params["repeat_revenue_pct"] is None
    assert params["gross_margin_pct"] == 42.5
    assert reasons == ["invalid_value:repeat_revenue_pct=3400000.0"]
