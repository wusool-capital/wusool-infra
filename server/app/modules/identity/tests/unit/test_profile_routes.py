"""Contract tests for `/me` and `/auth/logout`, and for the `require` permission check."""

import logging
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.auth import AccessClaims, AccessSignInError
from app.modules.events import ChangedFieldsDetail
from app.modules.identity import IdentityService, identity_service, router, write_context
from app.modules.identity.api import dependencies
from app.modules.identity.api.problems import install_identity_problem_handlers
from app.modules.identity.tests.unit.fakes import (
    JULES,
    NEW_UPDATED_AT,
    FakeProfiles,
    FakeUnit,
    FakeUsers,
)
from app.modules.utilities.api.problems import install_base_problem_handlers

_TOKEN = {"Cf-Access-Jwt-Assertion": "token"}
_IF_MATCH = {**_TOKEN, "If-Match": '"2026-12-01T09:00:00+00:00"'}


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, FakeProfiles, FakeUnit]:
    profiles = FakeProfiles()
    unit = FakeUnit(profiles=profiles)
    app = FastAPI()
    app.include_router(router)
    install_base_problem_handlers(app)
    install_identity_problem_handlers(app)
    app.dependency_overrides[identity_service] = lambda: IdentityService(FakeUsers(), profiles)
    app.dependency_overrides[write_context] = lambda: unit
    monkeypatch.setattr(
        dependencies, "get_settings", lambda: SimpleNamespace(enforce_permissions=False)
    )

    async def verify(token: str) -> AccessClaims:
        if token != "token":
            raise AccessSignInError("bad")
        return AccessClaims(email=JULES.email, sub="s")

    monkeypatch.setattr(dependencies, "access_configured", lambda: True)
    monkeypatch.setattr(dependencies, "verify_access_jwt", verify)
    return TestClient(app), profiles, unit


def test_me_returns_the_profile_roles_and_permissions_with_an_etag(parts) -> None:
    client, _, _ = parts

    response = client.get("/api/v1/me", headers=_TOKEN)

    body = response.json()
    assert response.status_code == 200
    assert (body["fullName"], body["timeZone"], body["whatsapp"]) == (
        "Jules Doe",
        "Asia/Dubai",
        "+971501234567",
    )
    assert body["roles"] == ["admin"]
    assert body["permissions"] == ["profile.edit_own", "profile.view_own"]
    assert response.headers["etag"] == f'"{parts[1].current.updated_at.isoformat()}"'


def test_a_patch_without_if_match_is_428_and_writes_nothing(parts) -> None:
    client, profiles, unit = parts

    response = client.patch("/api/v1/me", json={"title": "CEO"}, headers=_TOKEN)

    assert (response.status_code, response.json()["code"]) == (428, "if_match_required")
    assert profiles.updates == [] and unit.events == []


def test_a_stale_patch_is_412_and_writes_nothing(parts) -> None:
    client, profiles, unit = parts

    response = client.patch(
        "/api/v1/me",
        json={"title": "CEO"},
        headers={**_TOKEN, "If-Match": '"1999-01-01T00:00:00+00:00"'},
    )

    assert (response.status_code, response.json()["code"]) == (412, "stale_version")
    assert profiles.updates == [] and unit.events == []


def test_a_patch_updates_only_sent_fields_records_an_event_and_returns_a_new_etag(parts) -> None:
    client, profiles, unit = parts

    response = client.patch(
        "/api/v1/me", json={"title": "CEO", "fullName": "Jules D."}, headers=_IF_MATCH
    )

    body = response.json()
    assert response.status_code == 200
    assert (body["title"], body["fullName"], body["timeZone"]) == ("CEO", "Jules D.", "Asia/Dubai")
    assert response.headers["etag"] == f'"{NEW_UPDATED_AT.isoformat()}"'
    assert unit.events == [
        (
            "user.profile_updated",
            "Profile updated",
            ChangedFieldsDetail(changed_fields=("full_name", "title")),
        )
    ]
    assert profiles.updates[0].sent == frozenset({"title", "full_name"})


def test_whatsapp_is_normalised_to_e164(parts) -> None:
    client, profiles, _ = parts

    response = client.patch("/api/v1/me", json={"whatsapp": "+971 50 123 4567"}, headers=_IF_MATCH)

    assert response.status_code == 200
    assert response.json()["whatsapp"] == "+971501234567"


@pytest.mark.parametrize(
    "patch",
    [
        {"whatsapp": "0501234567"},
        {"whatsapp": "+971 1"},
        {"timeZone": "Mars/Olympus"},
        {"fullName": None},
        {"timeZone": None},
        {"unknown": "x"},
        {},
    ],
)
def test_an_invalid_patch_is_422_and_writes_nothing(parts, patch: dict[str, object]) -> None:
    client, profiles, unit = parts

    response = client.patch("/api/v1/me", json=patch, headers=_IF_MATCH)

    assert (response.status_code, response.json()["code"]) == (422, "invalid_request")
    assert profiles.updates == [] and unit.events == []


def test_a_patch_with_no_core_row_is_409(parts) -> None:
    client, profiles, unit = parts
    profiles.current = None

    response = client.patch("/api/v1/me", json={"title": "CEO"}, headers=_IF_MATCH)

    assert (response.status_code, response.json()["code"]) == (409, "profile_unavailable")
    assert unit.events == []


def test_logout_records_an_event_and_returns_the_access_logout_path(parts) -> None:
    client, _, unit = parts

    response = client.post("/api/v1/auth/logout", headers=_TOKEN)

    assert response.status_code == 200
    assert response.json() == {"logoutUrl": "/cdn-cgi/access/logout"}
    assert unit.events == [("user.logged_out", "Signed out", None)]


def test_a_missing_permission_is_403_when_enforced(parts, monkeypatch: pytest.MonkeyPatch) -> None:
    client, profiles, _ = parts
    profiles.permissions = frozenset()
    monkeypatch.setattr(
        dependencies, "get_settings", lambda: SimpleNamespace(enforce_permissions=True)
    )

    response = client.get("/api/v1/me", headers=_TOKEN)

    assert (response.status_code, response.json()["code"]) == (403, "forbidden")


def test_a_missing_permission_is_logged_and_allowed_when_not_enforced(
    parts, caplog: pytest.LogCaptureFixture
) -> None:
    client, profiles, _ = parts
    profiles.permissions = frozenset()

    with caplog.at_level(logging.WARNING):
        response = client.get("/api/v1/me", headers=_TOKEN)

    assert response.status_code == 200
    assert any(
        record.getMessage() == "Permission missing"
        and record.__dict__["permission"] == "profile.view_own"
        for record in caplog.records
    )
