"""`Idempotency-Key`: a repeat returns the first result, a failure frees the key."""

from collections.abc import AsyncIterator
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, Response
from fastapi.testclient import TestClient

from app.modules.identity import (
    Idempotent,
    WriteContext,
    idempotency_key,
    require_user,
    write_context,
)
from app.modules.identity.bootstrap import idempotency_store
from app.modules.identity.domain.idempotency import Replay
from app.modules.identity.tests.unit.fakes import JULES, FakeIdempotency, FakeProfiles, FakeUnit
from app.modules.utilities.api.problems import (
    ProblemError,
    install_base_problem_handlers,
    problem,
)

_KEY = {"Idempotency-Key": "abc"}
_NAMESPACED = "attio-jules:abc"


class _Calls:
    def __init__(self) -> None:
        self.count = 0
        self.fail = False


@pytest.fixture
def parts() -> tuple[TestClient, FakeIdempotency, _Calls]:
    store = FakeIdempotency()
    unit = FakeUnit(profiles=FakeProfiles(), store=store)
    calls = _Calls()
    app = FastAPI()
    install_base_problem_handlers(app)

    @app.post("/things", status_code=201)
    async def make(
        idem: Annotated[Idempotent, idempotency_key("thing.create")],
        unit_: Annotated[WriteContext, Depends(write_context)],
        response: Response,
    ) -> dict[str, str]:
        if idem.replay is not None:
            response.status_code = idem.replay.response_status
            return {"id": idem.replay.resource_id}
        calls.count += 1
        if calls.fail:
            raise problem(400, "bad", "Bad", "Nope.")
        await unit_.record_resource(
            event_type="thing.created",
            summary="Thing created",
            resource="thing",
            resource_id="t1",
            response_status=201,
            idempotency=idem,
        )
        return {"id": "t1"}

    app.dependency_overrides[idempotency_store] = lambda: store
    app.dependency_overrides[write_context] = lambda: unit
    app.dependency_overrides[require_user] = lambda: JULES
    return TestClient(app), store, calls


def test_the_first_request_runs_and_completes_its_claim(parts) -> None:
    client, store, calls = parts

    response = client.post("/things", headers=_KEY)

    assert (response.status_code, response.json(), calls.count) == (201, {"id": "t1"}, 1)
    assert store.rows[_NAMESPACED][1] == 201


def test_a_repeat_returns_the_first_result_without_running_again(parts) -> None:
    client, store, calls = parts
    client.post("/things", headers=_KEY)

    response = client.post("/things", headers=_KEY)

    assert (response.status_code, response.json(), calls.count) == (201, {"id": "t1"}, 1)


def test_a_repeat_while_the_first_is_running_is_409(parts) -> None:
    client, store, calls = parts
    store.rows[_NAMESPACED] = ("thing.create", None, None)

    response = client.post("/things", headers=_KEY)

    assert (response.status_code, response.json()["code"]) == (409, "request_in_progress")
    assert calls.count == 0


def test_a_key_used_for_another_request_is_422(parts) -> None:
    client, store, calls = parts
    store.rows[_NAMESPACED] = (
        "other.scope",
        201,
        Replay(resource="thing", resource_id="t9", response_status=201),
    )

    response = client.post("/things", headers=_KEY)

    assert (response.status_code, response.json()["code"]) == (422, "idempotency_key_reused")
    assert calls.count == 0


def test_a_failed_first_request_frees_the_key_for_a_retry(parts) -> None:
    client, store, calls = parts
    calls.fail = True

    failed = client.post("/things", headers=_KEY)
    calls.fail = False
    retried = client.post("/things", headers=_KEY)

    assert failed.status_code == 400
    assert store.released == [_NAMESPACED]
    assert (retried.status_code, calls.count) == (201, 2)


def test_a_request_without_a_key_is_never_claimed(parts) -> None:
    client, store, calls = parts

    client.post("/things")
    client.post("/things")

    assert store.rows == {} and calls.count == 2


async def test_a_route_error_is_thrown_into_a_yield_dependency() -> None:
    """The write transaction rolls back only if FastAPI throws the route's error into it."""
    seen: list[str] = []

    async def write() -> AsyncIterator[str]:
        try:
            yield "unit"
        except ProblemError:
            seen.append("thrown")
            raise

    app = FastAPI()
    install_base_problem_handlers(app)

    @app.post("/boom")
    async def boom(_unit: Annotated[str, Depends(write)]) -> dict[str, str]:
        raise problem(400, "bad", "Bad", "Nope.")

    TestClient(app).post("/boom")

    assert seen == ["thrown"]
