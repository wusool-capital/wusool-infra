from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.auth import AccessClaims, AccessSignInError
from app.modules.crm.api import router
from app.modules.crm.api.problems import install_problem_handlers
from app.modules.crm.application.lookup_service import LookupService
from app.modules.crm.application.service import CrmService
from app.modules.crm.bootstrap import crm_service, lookup_service
from app.modules.crm.domain.roles import (
    InvalidCursorError,
    InvalidRoleFieldsError,
    WriteLandedPartlyError,
)
from app.modules.crm.tests.unit.crm_fakes import (
    JULES,
    FakeLookups,
    FakeReader,
    FakeUsers,
    FakeWriter,
)
from app.modules.identity import IdentityService, identity_service, write_context
from app.modules.identity.api import dependencies
from app.modules.identity.bootstrap import idempotency_store
from app.modules.identity.tests.unit.fakes import FakeIdempotency, FakeProfiles, FakeUnit

_TOKEN = {"Cf-Access-Jwt-Assertion": "token"}


@dataclass
class _App:
    client: TestClient
    reader: FakeReader
    writer: FakeWriter
    unit: FakeUnit
    store: FakeIdempotency
    lookups: FakeLookups


@pytest.fixture
def app_parts(monkeypatch: pytest.MonkeyPatch) -> _App:
    reader = FakeReader()
    writer = FakeWriter(reader)
    store = FakeIdempotency()
    unit = FakeUnit(profiles=FakeProfiles(), store=store)
    lookups = FakeLookups()
    app = FastAPI()
    app.include_router(router.router)
    install_problem_handlers(app)
    app.dependency_overrides[crm_service] = lambda: CrmService(reader, writer)
    app.dependency_overrides[lookup_service] = lambda: LookupService(lookups)
    app.dependency_overrides[identity_service] = lambda: IdentityService(
        FakeUsers(), FakeProfiles(current=None)
    )
    app.dependency_overrides[write_context] = lambda: unit
    app.dependency_overrides[idempotency_store] = lambda: store

    async def verify(token: str) -> AccessClaims:
        if token != "token":
            raise AccessSignInError("bad")
        return AccessClaims(email=JULES.email, sub="s")

    monkeypatch.setattr(dependencies, "access_configured", lambda: True)
    monkeypatch.setattr(dependencies, "verify_access_jwt", verify)
    monkeypatch.setattr(
        dependencies, "get_settings", lambda: SimpleNamespace(enforce_permissions=False)
    )
    return _App(TestClient(app), reader, writer, unit, store, lookups)


@pytest.fixture
def parts(app_parts: _App) -> tuple[TestClient, FakeReader, FakeWriter]:
    return app_parts.client, app_parts.reader, app_parts.writer


def test_a_request_without_a_token_is_401_problem_json(parts) -> None:
    client, _, _ = parts

    response = client.get("/api/v1/buyer-roles")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "unauthenticated"


def test_the_list_uses_camel_case_and_passes_filters(parts) -> None:
    client, reader, _ = parts

    response = client.get("/api/v1/buyer-roles?sector=Dental&checkSize=1-5&q=acme", headers=_TOKEN)

    body = response.json()
    assert response.status_code == 200
    assert (body["matched"], body["total"], body["nextCursor"]) == (1, 1, None)
    assert body["rows"][0]["checkSizeMinUsd"] == 1e6
    # Attio's allowed statuses, not just the ones the rows hold.
    assert body["options"]["statuses"] == ["Active", "Dormant"]
    assert reader.seen_filters[0].text == "acme"


def test_a_bad_filter_is_a_422_problem(parts) -> None:
    client, _, _ = parts

    response = client.get("/api/v1/buyer-roles?checkSize=abc", headers=_TOKEN)

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "invalid_request"


def test_a_bad_cursor_is_a_400(parts, monkeypatch: pytest.MonkeyPatch) -> None:
    client, reader, _ = parts

    async def boom(*_args: object) -> None:
        raise InvalidCursorError("x")

    monkeypatch.setattr(reader, "buyers_page", boom)

    assert (
        client.get("/api/v1/buyer-roles?cursor=zzz", headers=_TOKEN).json()["code"]
        == "invalid_cursor"
    )


def test_a_duplicate_buyer_is_409(parts) -> None:
    client, _, writer = parts
    writer.add_outcome = "existing"

    response = client.post(
        "/api/v1/buyer-roles",
        json={"name": "Acme", "website": "acme.com", "sector": "Dental"},
        headers=_TOKEN,
    )

    assert (response.status_code, response.json()["code"]) == (409, "buyer_exists")


def test_a_new_buyer_is_201_with_location_and_etag(parts) -> None:
    client, _, _ = parts

    response = client.post(
        "/api/v1/buyer-roles",
        json={"name": "Newco", "website": "newco.com", "sector": "Dental"},
        headers=_TOKEN,
    )

    assert response.status_code == 201
    assert response.headers["location"] == "/api/v1/buyer-roles/b2"
    assert response.headers["etag"] == '"v1"'
    assert response.json()["name"] == "Newco"


def test_a_patch_without_if_match_is_428(parts) -> None:
    client, _, _ = parts

    response = client.patch("/api/v1/buyer-roles/b1", json={"notes": "x"}, headers=_TOKEN)

    assert (response.status_code, response.json()["code"]) == (428, "if_match_required")


def test_a_stale_patch_is_412_and_writes_nothing(parts) -> None:
    client, _, writer = parts

    response = client.patch(
        "/api/v1/buyer-roles/b1", json={"notes": "x"}, headers={**_TOKEN, "If-Match": '"old"'}
    )

    assert (response.status_code, response.json()["code"]) == (412, "stale_version")
    assert writer.edits == []


def test_a_patch_returns_the_new_version(parts) -> None:
    client, _, writer = parts

    response = client.patch(
        "/api/v1/seller-roles/s1",
        json={"openToSelling": "Interested"},
        headers={**_TOKEN, "If-Match": '"v1"'},
    )

    assert response.status_code == 200
    assert response.headers["etag"] == '"v2"'
    assert writer.edits == [("s1", JULES.id)]


def test_an_unknown_role_is_404(parts) -> None:
    client, _, _ = parts

    assert (
        client.get("/api/v1/seller-roles/missing", headers=_TOKEN).json()["code"]
        == "role_not_found"
    )


def test_refused_fields_come_back_as_422_with_each_problem(parts) -> None:
    client, _, writer = parts
    writer.error = InvalidRoleFieldsError(("notes: too long",))

    response = client.patch(
        "/api/v1/buyer-roles/b1", json={"notes": "x"}, headers={**_TOKEN, "If-Match": '"v1"'}
    )

    assert (response.status_code, response.json()["errors"]) == (422, ["notes: too long"])


def test_a_write_that_landed_partly_is_502_and_says_what_saved(parts) -> None:
    client, _, writer = parts
    writer.error = WriteLandedPartlyError(("Attio organization",), "db down")

    response = client.patch(
        "/api/v1/buyer-roles/b1", json={"notes": "x"}, headers={**_TOKEN, "If-Match": '"v1"'}
    )

    body = response.json()
    assert (response.status_code, body["code"], body["landed"]) == (
        502,
        "partial_write",
        ["Attio organization"],
    )
    assert "Retry" in body["detail"]


def test_a_new_seller_is_201_with_location_and_etag(parts) -> None:
    client, _, _ = parts

    response = client.post(
        "/api/v1/seller-roles",
        json={"name": "Fresh Co", "website": "fresh.com", "sector": "Clinic"},
        headers=_TOKEN,
    )

    assert response.status_code == 201
    assert response.headers["location"] == "/api/v1/seller-roles/s2"
    assert response.json()["name"] == "Fresh Co"


def test_a_duplicate_seller_is_409_seller_exists(parts) -> None:
    client, _, writer = parts
    writer.add_outcome = "existing"

    response = client.post(
        "/api/v1/seller-roles",
        json={"name": "Fresh Co", "website": "fresh.com", "sector": "Clinic"},
        headers=_TOKEN,
    )

    assert (response.status_code, response.json()["code"]) == (409, "seller_exists")


def test_the_single_role_read_returns_its_details(parts) -> None:
    client, _, _ = parts

    body = client.get("/api/v1/buyer-roles/b1", headers=_TOKEN).json()

    assert body["details"] == [
        {"key": "model", "value": "Model 1"},
        {"key": "client_type", "value": ["M&A"]},
    ]


def test_a_null_empties_a_field_but_an_unemptiable_detail_comes_back_as_422(parts) -> None:
    client, _, writer = parts

    cleared = client.patch(
        "/api/v1/buyer-roles/b1", json={"notes": None}, headers={**_TOKEN, "If-Match": '"v1"'}
    )
    refused = client.patch(
        "/api/v1/seller-roles/s1",
        json={"details": [{"key": "sector_focus", "value": []}]},
        headers={**_TOKEN, "If-Match": '"v1"'},
    )

    assert cleared.status_code == 200
    assert writer.changes[0].sent == {"notes"}
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_fields")
    assert "Sector focus can't be emptied" in refused.json()["errors"][0]
    assert len(writer.changes) == 1


def test_the_organization_lookup_passes_the_search_and_limit(app_parts: _App) -> None:
    response = app_parts.client.get("/api/v1/organizations?q=acme&limit=5", headers=_TOKEN)

    assert response.status_code == 200
    assert response.json() == {
        "rows": [{"id": "o1", "name": "Acme Capital", "hq": "UAE", "website": "acme.com"}],
        "nextCursor": None,
    }
    assert app_parts.lookups.seen == [("acme", None, 5)]


def test_the_person_lookup_returns_a_page_with_a_cursor(app_parts: _App) -> None:
    response = app_parts.client.get("/api/v1/people?q=ra", headers=_TOKEN)

    body = response.json()
    assert response.status_code == 200
    assert body["nextCursor"] == "next"
    assert body["rows"][0]["email"] == "r@acme.com"


@pytest.mark.parametrize("path", ["/api/v1/organizations?limit=101", "/api/v1/people?sort=-name"])
def test_a_lookup_outside_its_limits_or_sort_whitelist_is_422(app_parts: _App, path: str) -> None:
    response = app_parts.client.get(path, headers=_TOKEN)

    assert (response.status_code, response.json()["code"]) == (422, "invalid_request")


def test_a_repeated_buyer_create_with_the_same_key_returns_the_first_result(
    app_parts: _App,
) -> None:
    headers = {**_TOKEN, "Idempotency-Key": "k1"}
    body = {"name": "Newco", "website": "newco.com", "sector": "Dental"}

    first = app_parts.client.post("/api/v1/buyer-roles", json=body, headers=headers)
    second = app_parts.client.post("/api/v1/buyer-roles", json=body, headers=headers)

    assert (first.status_code, second.status_code) == (201, 201)
    assert second.json()["id"] == first.json()["id"] == "b2"
    assert second.headers["location"] == "/api/v1/buyer-roles/b2"
    assert len(app_parts.unit.resources) == 1
    assert app_parts.unit.resources[0]["resource"] == "buyer_role"


def test_a_buyer_create_is_recorded_once_per_request_without_a_key(app_parts: _App) -> None:
    body = {"name": "Newco", "website": "newco.com", "sector": "Dental"}

    app_parts.client.post("/api/v1/buyer-roles", json=body, headers=_TOKEN)
    app_parts.client.post("/api/v1/buyer-roles", json=body, headers=_TOKEN)

    assert len(app_parts.unit.resources) == 2


def test_a_repeat_while_the_first_create_runs_is_409(app_parts: _App) -> None:
    app_parts.store.rows["attio-jules:k2"] = ("buyer_role.create", None, None)
    headers = {**_TOKEN, "Idempotency-Key": "k2"}

    response = app_parts.client.post(
        "/api/v1/buyer-roles",
        json={"name": "Newco", "website": "newco.com", "sector": "Dental"},
        headers=headers,
    )

    assert (response.status_code, response.json()["code"]) == (409, "request_in_progress")


def test_a_failed_seller_create_frees_its_key(app_parts: _App) -> None:
    headers = {**_TOKEN, "Idempotency-Key": "k3"}
    body = {"name": "Fresh Co", "website": "fresh.com", "sector": "Clinic"}
    app_parts.writer.add_outcome = "existing"

    failed = app_parts.client.post("/api/v1/seller-roles", json=body, headers=headers)
    app_parts.writer.add_outcome = "added"
    retried = app_parts.client.post("/api/v1/seller-roles", json=body, headers=headers)

    assert (failed.status_code, failed.json()["code"]) == (409, "seller_exists")
    assert (retried.status_code, retried.json()["id"]) == (201, "s2")
    assert len(app_parts.unit.resources) == 1


def test_a_missing_permission_is_403_when_enforced(
    app_parts: _App, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        dependencies, "get_settings", lambda: SimpleNamespace(enforce_permissions=True)
    )

    response = app_parts.client.get("/api/v1/buyer-roles", headers=_TOKEN)

    assert (response.status_code, response.json()["code"]) == (403, "forbidden")
