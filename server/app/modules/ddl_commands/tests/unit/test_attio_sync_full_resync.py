from types import SimpleNamespace

import pytest

from app.models import Organization
from app.modules.ddl_commands.scripts import attio_sync_full_resync as full_resync


@pytest.fixture(autouse=True)
def recorded_runs(monkeypatch):
    """`run()` records each pass in `attio_sync_state` and runs the core gap
    report, both against whatever `DATABASE_URL` points at. Stub them."""
    runs = SimpleNamespace(calls=[], crashes=[])

    async def record_run(summary, total_ok, total_failed, duration):
        runs.calls.append((dict(summary), total_ok, total_failed))

    async def record_crash(exc, duration):
        runs.crashes.append(exc)

    async def no_gaps() -> int:
        return 0

    monkeypatch.setattr(full_resync, "_record_run", record_run)
    monkeypatch.setattr(full_resync, "_record_crash", record_crash)
    # The core gap report reads the database too; its own tests cover it.
    monkeypatch.setattr(full_resync, "run_core_gap_report", no_gaps)
    return runs


def _entry(entry_id: str, org_id: str) -> dict:
    return {"id": {"entry_id": entry_id}, "parent_record_id": {"record_id": org_id}}


class _FakeClient:
    def __init__(self, pages: dict[str, list[list[dict]]]) -> None:
        self._pages = pages

    async def post(self, path: str, json_body: dict) -> dict:
        list_slug = path.split("/")[2]
        pages = self._pages.get(list_slug, [])
        offset = json_body["offset"]
        page_index = offset // json_body["limit"]
        page = pages[page_index] if page_index < len(pages) else []
        return {"data": page}

    async def get(self, path: str) -> dict:
        raise AssertionError("not used by this test")

    async def patch(self, path: str, json_body: dict) -> dict:
        raise AssertionError("not used by this test")


class _FakeAttioClient:
    """Stands in for `AttioClient` in `run()`-level tests -- just needs the
    `aclose()` `run()` always calls in its `finally` block."""

    async def aclose(self) -> None:
        pass


async def test_page_through_yields_pages_without_collecting_the_listing() -> None:
    client = _FakeClient({"organizations": [[{"id": 1}, {"id": 2}], [{"id": 3}]]})

    pages = []
    original_size = full_resync._PAGE_SIZE
    full_resync._PAGE_SIZE = 2
    try:
        async for page in full_resync._page_through(client, "/objects/organizations/records/query"):
            pages.append(page)
    finally:
        full_resync._PAGE_SIZE = original_size

    assert pages == [[{"id": 1}, {"id": 2}], [{"id": 3}]]


async def test_streaming_entity_writes_each_page_before_fetching_the_next(monkeypatch) -> None:
    events = []

    async def pages(client, path):
        events.append("fetch-1")
        yield [{"attio_id": "a", "raw_attio": {"page": 1}}]
        events.append("fetch-2")
        yield [{"attio_id": "b", "raw_attio": {"page": 2}}]

    async def write(model, rows, **kwargs):
        events.append(f"write-{rows[0]['attio_id']}")
        return len(rows), 0, {rows[0]["attio_id"]: rows[0]["raw_attio"]}

    async def count(table):
        return 2

    monkeypatch.setattr(full_resync, "_page_through", pages)
    monkeypatch.setattr(full_resync, "_write_batches_concurrently", write)
    monkeypatch.setattr(full_resync, "_count", count)

    result = await full_resync._sync_streaming_entity(
        _FakeClient({}), Organization, "organizations", "ignored", lambda row: row
    )

    assert result == (2, 0)
    assert events == ["fetch-1", "write-a", "fetch-2", "write-b"]


async def test_safe_fetch_returns_none_and_logs_on_failure() -> None:
    async def failing():
        raise RuntimeError("Attio 500")
        yield []

    assert await full_resync._safe_fetch(failing(), "organizations") is None


async def test_safe_fetch_returns_result_on_success() -> None:
    async def ok():
        yield ["a", "b"]

    assert await full_resync._safe_fetch(ok(), "organizations") == ["a", "b"]


def test_chunk_splits_into_fixed_size_pages() -> None:
    assert full_resync._chunk(list(range(7)), 3) == [[0, 1, 2], [3, 4, 5], [6]]


def test_chunk_empty_list() -> None:
    assert full_resync._chunk([], 3) == []


async def test_write_batches_concurrently_aggregates_across_pages(monkeypatch) -> None:
    calls = []

    async def fake_upsert_batch_with_retry(model, page, page_label="", **kwargs):
        calls.append(page)
        return len(page), 0, {row["attio_id"]: row["raw_attio"] for row in page}

    monkeypatch.setattr(
        "app.modules.ddl_commands.persistence.attio_sync.upsert_batch_with_retry",
        fake_upsert_batch_with_retry,
    )
    monkeypatch.setattr(full_resync, "_PAGE_SIZE", 2)

    rows = [{"attio_id": str(i), "raw_attio": {"i": i}} for i in range(5)]
    ok, failed, returned = await full_resync._write_batches_concurrently(Organization, rows)

    assert ok == 5
    assert failed == 0
    assert returned == {str(i): {"i": i} for i in range(5)}
    assert len(calls) == 3  # 5 rows / page size 2 -> 3 pages


async def test_write_and_verify_flags_count_mismatch(monkeypatch) -> None:
    async def fake_write_batches(model, rows, **kwargs):
        return len(rows), 0, {r["attio_id"]: r["raw_attio"] for r in rows}

    async def fake_count(table):
        return 1  # only 1 row actually landed, though 2 were expected

    monkeypatch.setattr(full_resync, "_write_batches_concurrently", fake_write_batches)
    monkeypatch.setattr(full_resync, "_count", fake_count)

    rows = [
        {"attio_id": "a", "raw_attio": {"v": 1}},
        {"attio_id": "b", "raw_attio": {"v": 2}},
    ]
    ok, failed = await full_resync._write_and_verify(Organization, "organizations", rows, 2)

    assert ok == 2
    assert failed == 1  # count mismatch flagged even though the writes themselves succeeded


async def test_write_and_verify_flags_content_mismatch(monkeypatch) -> None:
    async def fake_write_batches(model, rows, **kwargs):
        # Simulate the DB returning a different raw_attio than what was sent.
        return len(rows), 0, {"a": {"v": "WRONG"}}

    async def fake_count(table):
        return 1

    monkeypatch.setattr(full_resync, "_write_batches_concurrently", fake_write_batches)
    monkeypatch.setattr(full_resync, "_count", fake_count)

    rows = [{"attio_id": "a", "raw_attio": {"v": 1}}]
    ok, failed = await full_resync._write_and_verify(Organization, "organizations", rows, 1)

    assert ok == 1
    assert failed == 1  # content mismatch flagged despite the count matching


async def test_write_and_verify_passes_when_everything_matches(monkeypatch) -> None:
    async def fake_write_batches(model, rows, **kwargs):
        return len(rows), 0, {r["attio_id"]: r["raw_attio"] for r in rows}

    async def fake_count(table):
        return 1

    monkeypatch.setattr(full_resync, "_write_batches_concurrently", fake_write_batches)
    monkeypatch.setattr(full_resync, "_count", fake_count)

    rows = [{"attio_id": "a", "raw_attio": {"v": 1}}]
    ok, failed = await full_resync._write_and_verify(Organization, "organizations", rows, 1)

    assert ok == 1
    assert failed == 0


async def test_reconcile_roles_groups_by_org_and_isolates_failures(monkeypatch) -> None:
    client = _FakeClient({})
    entries = [
        _entry("entry-1", "org-a"),
        _entry("entry-2", "org-a"),  # duplicate for org-a
        _entry("entry-3", "org-b"),
    ]

    async def fake_reconcile(client, list_slug, siblings):
        parent = siblings[0]["parent_record_id"]["record_id"]
        if parent == "org-b":
            raise RuntimeError("boom")
        # (entry, is_active) pairs, matching the real function's contract
        return [(entry, i == 0) for i, entry in enumerate(siblings)]

    monkeypatch.setattr(
        "app.modules.ddl_commands.persistence.attio_sync._reconcile_active_entry", fake_reconcile
    )

    rows, reconcile_failed = await full_resync._reconcile_roles(
        client,
        "buyer_role",
        entries,
        lambda org_id, entry, is_active: {"org_id": org_id, "is_active": is_active},
    )

    # org-a's 2 duplicate entries each get their own row now (2026-08-28
    # pluralization -- Postgres mirrors every entry, not just the winner).
    assert rows == [
        {"org_id": "org-a", "is_active": True},
        {"org_id": "org-a", "is_active": False},
    ]
    assert reconcile_failed == 1  # org-b's reconciliation failed and was skipped


async def test_run_raises_systemexit_on_any_failure(monkeypatch) -> None:
    """The GH Actions/SSM caller must see a non-zero exit if anything in the
    nightly pass failed — a silent partial failure defeats the point of a
    safety net."""
    monkeypatch.setattr(full_resync, "import_all_models", lambda: None)
    monkeypatch.setattr(
        "app.modules.ddl_commands.scripts.attio_sync_full_resync.AttioClient",
        lambda api_key: _FakeAttioClient(),
    )

    async def no_users(client, *args):
        return 0

    async def empty_page(client, path):
        yield []

    async def no_ids(table):
        return set()

    async def noop_write(model, table, rows, expected_count, verify_count=True, **kwargs):
        return 0, 0

    async def noop_reconcile(client, list_slug, entries, build_params):
        return [], 0

    async def noop_streaming(
        client, model, table, path, mapper, seen_ids=None, verify_count=True, **kwargs
    ):
        return 0, 0

    monkeypatch.setattr(full_resync.upsert, "sync_all_users", no_users)
    monkeypatch.setattr(full_resync, "_page_through", empty_page)
    monkeypatch.setattr(full_resync, "_sync_streaming_entity", noop_streaming)

    async def _no_reconcile(table, live_ids, *args):
        return 0

    monkeypatch.setattr(full_resync, "_reconcile_deletions", _no_reconcile)
    monkeypatch.setattr(full_resync, "_existing_ids", no_ids)
    monkeypatch.setattr(full_resync, "_write_and_verify", noop_write)
    monkeypatch.setattr(full_resync, "_reconcile_roles", noop_reconcile)

    # Nothing fetched, nothing to write -> should NOT raise.
    await full_resync.run()


async def test_run_raises_systemexit_when_a_table_has_failures(monkeypatch) -> None:
    monkeypatch.setattr(full_resync, "import_all_models", lambda: None)
    monkeypatch.setattr(
        "app.modules.ddl_commands.scripts.attio_sync_full_resync.AttioClient",
        lambda api_key: _FakeAttioClient(),
    )

    async def no_users(client, *args):
        return 0

    async def one_record_page(client, path):
        yield [{"id": {"record_id": "only-one"}, "values": {}}] if "organizations" in path else []

    async def no_ids(table):
        return set()

    async def failing_write(model, table, rows, expected_count, verify_count=True, **kwargs):
        return 0, 1

    async def noop_streaming(
        client, model, table, path, mapper, seen_ids=None, verify_count=True, **kwargs
    ):
        return 0, 0

    monkeypatch.setattr(full_resync.upsert, "sync_all_users", no_users)
    monkeypatch.setattr(full_resync, "_page_through", one_record_page)
    # Organizations/person/deals sync through `_sync_streaming_entity`, not
    # `_write_and_verify` below — without this mock too, this "unit" test
    # silently performs a real write via the real `get_sessionmaker()`
    # against whatever database `DATABASE_URL` points to (confirmed live:
    # it leaked a stub "Unnamed Organization [only-one]" row into a real
    # local Postgres, which then broke an unrelated e2e test's row count).
    monkeypatch.setattr(full_resync, "_sync_streaming_entity", noop_streaming)

    async def _no_reconcile(table, live_ids, *args):
        return 0

    monkeypatch.setattr(full_resync, "_reconcile_deletions", _no_reconcile)
    monkeypatch.setattr(full_resync, "_existing_ids", no_ids)
    monkeypatch.setattr(full_resync, "_write_and_verify", failing_write)

    with pytest.raises(SystemExit):
        await full_resync.run()


async def test_run_continues_past_a_failed_entity_listing(monkeypatch) -> None:
    """A failure just listing one entity's records (Attio 500, exhausted
    retries, malformed page) must not prevent every entity after it from
    being attempted that night — this is the exact failure mode the nightly
    safety net exists to guard against."""
    monkeypatch.setattr(full_resync, "import_all_models", lambda: None)
    monkeypatch.setattr(
        "app.modules.ddl_commands.scripts.attio_sync_full_resync.AttioClient",
        lambda api_key: _FakeAttioClient(),
    )

    async def no_users(client, *args):
        return 0

    async def flaky_page(client, path):
        if "organizations" in path:
            raise RuntimeError("Attio 500")
        if "person" in path:
            yield [{"id": {"record_id": "person-1"}, "values": {}}]
        else:
            yield []

    async def no_ids(table):
        return set()

    # This test is about run() surviving a failed listing, not about
    # reconciliation -- which has its own tests below and would otherwise try
    # to open a real connection here.
    async def no_reconcile(table, live_ids, *args):
        return 0

    write_calls = []

    async def recording_batch(model, rows, **kwargs):
        write_calls.append(model.__tablename__)
        return len(rows), 0, {row["attio_id"]: row["raw_attio"] for row in rows}

    async def count(table):
        return 1

    monkeypatch.setattr(full_resync.upsert, "sync_all_users", no_users)
    monkeypatch.setattr(full_resync, "_page_through", flaky_page)
    monkeypatch.setattr(full_resync, "_existing_ids", no_ids)
    monkeypatch.setattr(full_resync, "_reconcile_deletions", no_reconcile)
    monkeypatch.setattr(full_resync, "_write_batches_concurrently", recording_batch)
    monkeypatch.setattr(full_resync, "_count", count)

    with pytest.raises(SystemExit):
        await full_resync.run()

    assert "person" in write_calls  # ran despite organizations' listing failing first


async def test_run_reports_users_sync_failure(monkeypatch) -> None:
    """A users-sync failure alone must still fail the whole run — it's not
    a table that gets silently skipped just because it runs first."""
    monkeypatch.setattr(full_resync, "import_all_models", lambda: None)
    monkeypatch.setattr(
        "app.modules.ddl_commands.scripts.attio_sync_full_resync.AttioClient",
        lambda api_key: _FakeAttioClient(),
    )

    async def failing_users(client, *args):
        raise RuntimeError("boom")

    async def empty_page(client, path):
        yield []

    async def no_ids(table):
        return set()

    async def noop_write(model, table, rows, expected_count, verify_count=True, **kwargs):
        return 0, 0

    async def noop_reconcile(client, list_slug, entries, build_params):
        return [], 0

    monkeypatch.setattr(full_resync.upsert, "sync_all_users", failing_users)
    monkeypatch.setattr(full_resync, "_page_through", empty_page)
    monkeypatch.setattr(full_resync, "_existing_ids", no_ids)
    monkeypatch.setattr(full_resync, "_write_and_verify", noop_write)
    monkeypatch.setattr(full_resync, "_reconcile_roles", noop_reconcile)

    # This test is about the users step failing; reconciliation now reads the
    # live row count even on the zero-ids path, which would open a real
    # connection here.
    async def _no_reconcile(table, live_ids, *args):
        return 0

    monkeypatch.setattr(full_resync, "_reconcile_deletions", _no_reconcile)

    with pytest.raises(SystemExit):
        await full_resync.run()


# ---------------------------------------------------------------------------
# One SOURCE workspace, two environments
# ---------------------------------------------------------------------------


async def test_run_refuses_to_run_in_test_scope(monkeypatch) -> None:
    """The nightly resync writes the production database wholesale. Pointed
    at the dev sandbox it would overwrite thousands of rows and wipe the
    test data devs had just created — worse than a skipped night, so this is
    the one place a hard stop beats failing safe."""
    monkeypatch.setattr(full_resync, "attio_is_test", lambda: True)

    def _unreachable(*_args, **_kwargs):
        raise AssertionError("nothing should run once the scope check has tripped")

    monkeypatch.setattr(full_resync.upsert, "sync_all_users", _unreachable)

    with pytest.raises(SystemExit):
        await full_resync._run(_FakeClient({}))


async def test_streaming_entity_skips_out_of_scope_records(monkeypatch) -> None:
    """Out-of-scope records must not be mapped, written, or counted — the
    count check compares against the in-scope total."""
    page = [
        {"id": {"record_id": "prod-1"}, "values": {}},
        {
            "id": {"record_id": "test-1"},
            "values": {"is_test": [{"active_until": None, "value": True}]},
        },
    ]
    mapped: list[str] = []

    async def pages(client, path):
        yield page

    async def write(model, rows, **kwargs):
        return len(rows), 0, {}

    async def count(table):
        return 1

    def mapper(record):
        mapped.append(record["id"]["record_id"])
        return {"attio_id": record["id"]["record_id"], "raw_attio": record}

    monkeypatch.setattr(full_resync, "_page_through", pages)
    monkeypatch.setattr(full_resync, "_write_batches_concurrently", write)
    monkeypatch.setattr(full_resync, "_count", count)

    ok, failed = await full_resync._sync_streaming_entity(
        _FakeClient({}),
        Organization,
        "organizations",
        "/objects/organizations/records/query",
        mapper,
    )

    assert mapped == ["prod-1"]
    assert (ok, failed) == (1, 0)


class _FakeResult:
    def __init__(self, value) -> None:
        self._value = value

    def scalar_one(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._value


class _FakeSession:
    """Records every statement `_reconcile_deletions` runs and answers the
    counting queries from canned values, so the guard can be tested without a
    database. `scalars` is answered with a list for the sample query."""

    def __init__(self, answers: list) -> None:
        self._answers = list(answers)
        self.statements: list[str] = []
        self.committed = False

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.statements.append(sql)
        # Only SELECTs consume a canned answer -- an UPDATE's result is never
        # read, and letting it pop one would silently shift every later answer.
        if sql.startswith("SELECT") and self._answers:
            return _FakeResult(self._answers.pop(0))
        return _FakeResult(0)

    async def commit(self) -> None:
        self.committed = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> None:
        return None


def _install_session(monkeypatch, session: _FakeSession) -> None:
    monkeypatch.setattr(full_resync, "get_sessionmaker", lambda: lambda: session)


def _updates(session: _FakeSession) -> list[str]:
    return [s for s in session.statements if s.startswith("UPDATE")]


async def test_reconcile_refuses_when_attio_returns_zero_ids(monkeypatch) -> None:
    """The whole-mirror wipe case: an empty page-through must never be read as
    "everything was deleted". Mirrors sync-source-to-prod.ps1's own guard."""
    session = _FakeSession([3366])  # rows exist, so zero ids is implausible
    _install_session(monkeypatch, session)

    # A refusal is a failure: the mirror is knowingly unconverged.
    assert await full_resync._reconcile_deletions("organizations", set()) == 1
    # It looked, but wrote nothing.
    assert not any(s.startswith("UPDATE") for s in session.statements)
    assert not session.committed


async def test_reconcile_is_a_noop_when_both_sides_are_empty(monkeypatch) -> None:
    """Zero ids only matters if there is something to lose. An empty Attio
    listing next to an empty table means the two agree -- a fresh environment,
    or an object not in use -- and must not fail the nightly forever. Caught by
    CI on 2026-09-16: the e2e resync test has no notes on either side and the
    blunter guard failed the whole job.
    """
    session = _FakeSession([0])
    _install_session(monkeypatch, session)

    assert await full_resync._reconcile_deletions("notes", set()) == 0
    assert not any(s.startswith("UPDATE") for s in session.statements)
    assert not session.committed


async def test_reconcile_refuses_when_stale_share_exceeds_allowance(monkeypatch) -> None:
    """A partial page-through is the realistic failure: Attio returns half the
    records, so the rest look deleted. 500 stale of 1000 live is far above the
    2% allowance, so it must report and write nothing."""
    session = _FakeSession([500, 1000, ["a", "b"]])
    _install_session(monkeypatch, session)

    assert await full_resync._reconcile_deletions("person", {"keep-1"}) == 1
    assert _updates(session) == []
    assert not session.committed


async def test_reconcile_writes_when_within_allowance(monkeypatch) -> None:
    # stale=3, live=1000 (allowance 20), cleared=2, final live count 2 == len(ids)
    session = _FakeSession([3, 1000, 2, 2])
    _install_session(monkeypatch, session)

    assert await full_resync._reconcile_deletions("deals", {"keep-1", "keep-2"}) == 0
    updates = _updates(session)
    assert len(updates) == 2
    assert "SET removed_at = now()" in updates[0]
    assert "SET removed_at = NULL" in updates[1]
    assert session.committed


async def test_reconcile_allows_a_small_absolute_count_on_a_tiny_table(monkeypatch) -> None:
    """2% of a 20-row table is 0, which would make every deletion implausible.
    The absolute floor keeps small tables (deals, roles in DEV) reconcilable."""
    # 4 stale of 20 live: over 2%, under the floor of 10. Final count 1 == len(ids).
    session = _FakeSession([4, 20, 0, 1])
    _install_session(monkeypatch, session)

    assert await full_resync._reconcile_deletions("seller_roles", {"keep"}) == 0
    assert len(_updates(session)) == 2


async def test_reconcile_keys_roles_on_legacy_entry_id(monkeypatch) -> None:
    """Roles must reconcile on the same key the webhook's delete handlers use;
    keying on org_attio_id would wipe every sibling entry of one org."""
    session = _FakeSession([0, 100, 0, 1])
    _install_session(monkeypatch, session)

    await full_resync._reconcile_deletions("buyer_roles", {"entry-1"})

    assert all("legacy_entry_id = ANY" in s for s in _updates(session))
    assert not any("org_attio_id" in s for s in session.statements)


async def test_streaming_entity_collects_ids_for_reconciliation(monkeypatch) -> None:
    """The id set feeding reconciliation is gathered during the same
    page-through that writes, so no second pass over Attio is needed."""

    async def pages(client, path):
        yield [{"id": {"record_id": "org-1"}}, {"id": {"record_id": "org-2"}}]
        yield [{"id": {"record_id": "org-3"}}]

    async def write(model, rows, **kwargs):
        return (len(rows), 0, {})

    async def count(table):
        return 3

    monkeypatch.setattr(full_resync, "_page_through", pages)
    monkeypatch.setattr(full_resync, "_write_batches_concurrently", write)
    monkeypatch.setattr(full_resync, "_count", count)
    monkeypatch.setattr(full_resync.upsert, "in_scope", lambda record: True)

    seen: set[str] = set()
    await full_resync._sync_streaming_entity(
        object(),
        Organization,
        "organizations",
        "/objects/organizations/records/query",
        lambda r: {"attio_id": r["id"]["record_id"], "raw_attio": r},
        seen,
    )

    assert seen == {"org-1", "org-2", "org-3"}


async def test_reconcile_reports_failure_when_mirror_still_diverges(monkeypatch) -> None:
    """The count assertion lives here, after the write. If Postgres still holds
    a different number of live rows than Attio returned once reconciliation has
    run, that is real divergence and must fail the job."""
    # stale=0 so nothing is stamped, but the final count (7) still disagrees
    # with the 2 ids Attio returned.
    session = _FakeSession([0, 100, 0, 7])
    _install_session(monkeypatch, session)

    assert await full_resync._reconcile_deletions("deals", {"a", "b"}) == 1


async def test_pending_deletions_do_not_fail_before_reconciliation(monkeypatch) -> None:
    """The regression this change exists for. On 2026-09-15 buyer_roles and
    seller_roles both reconciled cleanly and the job still went red, because
    `_sync_streaming_entity` counted rows *before* reconciliation removed them.
    With verify_count=False that premature check is gone, so a table with
    pending deletions reports no failure of its own.
    """

    async def pages(client, path):
        yield [{"id": {"record_id": "a"}}, {"id": {"record_id": "b"}}]

    async def write(model, rows, **kwargs):
        return (len(rows), 0, {})

    async def count(table):
        # Postgres still has 5 live rows; Attio returned 2. Before this change
        # that difference alone failed the job.
        return 5

    monkeypatch.setattr(full_resync, "_page_through", pages)
    monkeypatch.setattr(full_resync, "_write_batches_concurrently", write)
    monkeypatch.setattr(full_resync, "_count", count)
    monkeypatch.setattr(full_resync.upsert, "in_scope", lambda record: True)

    ok, failed = await full_resync._sync_streaming_entity(
        object(),
        Organization,
        "organizations",
        "/objects/organizations/records/query",
        lambda r: {"attio_id": r["id"]["record_id"], "raw_attio": r},
        None,
        verify_count=False,
    )

    assert failed == 0, "a pending deletion must not fail the sync step itself"
    assert ok == 2


async def test_notes_reconcile_ignores_locally_authored_rows(monkeypatch) -> None:
    """The reason notes could not be reconciled until `attio_id` existed. A
    meeting summary whose Attio push failed keeps a local gen_random_uuid()
    `id` and a NULL `attio_id`; keying on `attio_id` means the SQL can never
    select it, because `NULL = ANY(...)` is never true.

    Asserted on the generated SQL rather than on a fake's arithmetic: the
    protection is the `attio_id IS NOT NULL` predicate plus the key choice, and
    those are what must not regress.
    """
    session = _FakeSession([0, 394, 0, 1])
    _install_session(monkeypatch, session)

    await full_resync._reconcile_deletions("notes", {"note-1"})

    assert full_resync._RECONCILE_KEY["notes"] == "attio_id", "notes must never key on id"
    selects = [s for s in session.statements if s.startswith("SELECT")]
    assert selects, "expected the reconciliation to inspect the table"
    # A NULL-attio_id row must be unreachable by every statement, in one of
    # two equivalent ways: an explicit `attio_id IS NOT NULL`, or a match on
    # `attio_id = ANY(...)`, which NULL can never satisfy.
    for statement in selects:
        assert "attio_id IS NOT NULL" in statement or "attio_id = ANY" in statement, (
            f"locally-authored notes must be unreachable from every query: {statement}"
        )
    for statement in session.statements:
        assert "id = ANY" not in statement.replace("attio_id = ANY", ""), (
            "notes must not be matched on the primary key"
        )


async def test_run_hands_its_totals_to_the_state_recorder(monkeypatch, recorded_runs) -> None:
    await test_run_raises_systemexit_on_any_failure(monkeypatch)

    ((summary, total_ok, total_failed),) = recorded_runs.calls
    assert total_failed == 0
    assert total_ok == sum(ok for ok, _ in summary.values())
    assert set(summary) >= {"users", "organizations", "deals", "buyer_role", "seller_role", "note"}


# Captured at import, before the autouse fixture above replaces them on the module.
_real_record_run = full_resync._record_run
_real_record_crash = full_resync._record_crash


def _fake_persistence(monkeypatch, *, prune_error=None, record_error=None) -> SimpleNamespace:
    seen = SimpleNamespace(pruned_with=[], summaries=[])

    async def prune(retention_days):
        seen.pruned_with.append(retention_days)
        if prune_error:
            raise prune_error
        return 7

    async def record(summary):
        if record_error:
            raise record_error
        seen.summaries.append(summary)

    monkeypatch.setattr(full_resync, "prune_raw_events", prune)
    monkeypatch.setattr(full_resync, "record_resync_state", record)
    return seen


async def test_record_run_prunes_then_records_a_succeeded_summary(monkeypatch) -> None:
    seen = _fake_persistence(monkeypatch)

    await _real_record_run({"organizations": (5, 0), "deals": (3, 0)}, 8, 0, 12.34)

    assert seen.pruned_with == [90]
    (summary,) = seen.summaries
    assert (summary.status, summary.total_synced, summary.total_failed) == ("succeeded", 8, 0)
    assert summary.raw_events_pruned == 7
    assert summary.duration_seconds == 12.3
    assert [(o.name, o.synced, o.failed) for o in summary.objects] == [
        ("organizations", 5, 0),
        ("deals", 3, 0),
    ]


async def test_record_run_marks_a_pass_with_failures_failed(monkeypatch) -> None:
    seen = _fake_persistence(monkeypatch)

    await _real_record_run({"person": (1, 2)}, 1, 2, 1.0)

    assert seen.summaries[0].status == "failed"


async def test_a_failing_prune_still_records_the_run_with_zero_pruned(monkeypatch) -> None:
    seen = _fake_persistence(monkeypatch, prune_error=RuntimeError("db down"))

    await _real_record_run({"person": (1, 0)}, 1, 0, 1.0)

    assert seen.summaries[0].raw_events_pruned == 0


async def test_record_run_never_raises(monkeypatch) -> None:
    _fake_persistence(
        monkeypatch, prune_error=RuntimeError("db down"), record_error=RuntimeError("db down")
    )

    await _real_record_run({"person": (1, 0)}, 1, 0, 1.0)  # must not raise


async def test_a_crashed_run_is_recorded_as_failed_and_still_raises(
    monkeypatch, recorded_runs
) -> None:
    monkeypatch.setattr(full_resync, "import_all_models", lambda: None)
    monkeypatch.setattr(full_resync, "AttioClient", lambda api_key: _FakeAttioClient())

    async def boom(client):
        raise RuntimeError("attio down")

    monkeypatch.setattr(full_resync, "_run", boom)

    with pytest.raises(RuntimeError, match="attio down"):
        await full_resync.run()

    assert [str(e) for e in recorded_runs.crashes] == ["attio down"]


async def test_record_crash_writes_a_failed_summary_with_the_error(monkeypatch) -> None:
    seen = _fake_persistence(monkeypatch)

    await _real_record_crash(RuntimeError("attio down"), 3.21)

    (summary,) = seen.summaries
    assert (summary.status, summary.total_failed, summary.objects) == ("failed", 0, [])
    assert summary.error == "RuntimeError"
    assert summary.duration_seconds == 3.2


async def test_record_crash_never_raises(monkeypatch) -> None:
    _fake_persistence(monkeypatch, record_error=RuntimeError("db down"))

    await _real_record_crash(RuntimeError("attio down"), 1.0)  # must not raise


async def test_the_core_gap_report_is_skipped_while_the_dual_write_is_off(monkeypatch) -> None:
    calls = []

    async def failing_report() -> int:
        calls.append("report")
        return 1

    monkeypatch.setattr(full_resync, "run_core_gap_report", failing_report)
    monkeypatch.setattr(full_resync, "core_dual_write_enabled", lambda: False)

    assert await full_resync._check_core_gaps() is False
    assert calls == []


async def test_the_core_gap_report_runs_and_can_fail_once_the_dual_write_is_on(monkeypatch) -> None:
    outcomes = iter([1, 0])

    async def report() -> int:
        return next(outcomes)

    monkeypatch.setattr(full_resync, "run_core_gap_report", report)
    monkeypatch.setattr(full_resync, "core_dual_write_enabled", lambda: True)

    assert await full_resync._check_core_gaps() is True
    assert await full_resync._check_core_gaps() is False
