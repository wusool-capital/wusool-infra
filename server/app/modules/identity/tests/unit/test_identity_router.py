from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.auth import AccessClaims, AccessKeysUnavailableError, AccessSignInError
from app.modules.identity import IdentityService, SignedInUser, identity_service, router
from app.modules.identity.api import dependencies
from app.modules.identity.domain.profile import CoreProfile
from app.modules.utilities.api.problems import install_base_problem_handlers

_JULES = SignedInUser(id="attio-jules", name="Jules", email="jules@wusoolcapital.com")
_TOKEN = {"Cf-Access-Jwt-Assertion": "token"}


class _Users:
    def __init__(self) -> None:
        self.members = {_JULES.email: _JULES}

    async def member_by_email(self, email: str) -> SignedInUser | None:
        return self.members.get(email)


class _Profiles:
    async def find(self, user: SignedInUser) -> CoreProfile | None:
        return None

    async def permission_codes(self, core_user_id: UUID) -> frozenset[str]:
        return frozenset()


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, _Users]:
    users = _Users()
    app = FastAPI()
    app.include_router(router)
    install_base_problem_handlers(app)
    app.dependency_overrides[identity_service] = lambda: IdentityService(users, _Profiles())

    async def verify(token: str) -> AccessClaims:
        if token != "token":
            raise AccessSignInError("bad")
        return AccessClaims(email=_JULES.email, sub="s")

    monkeypatch.setattr(dependencies, "access_configured", lambda: True)
    monkeypatch.setattr(dependencies, "verify_access_jwt", verify)
    return TestClient(app), users


def test_a_request_without_a_token_is_401_problem_json(parts) -> None:
    client, _ = parts

    response = client.get("/api/v1/me")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "unauthenticated"


def test_a_bad_token_is_401(parts) -> None:
    client, _ = parts

    response = client.get("/api/v1/me", headers={"Cf-Access-Jwt-Assertion": "nope"})

    assert (response.status_code, response.json()["code"]) == (401, "invalid_token")


def test_an_unknown_email_is_403(parts) -> None:
    client, users = parts
    users.members.clear()

    response = client.get("/api/v1/me", headers=_TOKEN)

    assert (response.status_code, response.json()["code"]) == (403, "unknown_user")


def test_an_unconfigured_server_is_503(parts, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = parts
    monkeypatch.setattr(dependencies, "access_configured", lambda: False)

    assert client.get("/api/v1/me", headers=_TOKEN).status_code == 503


def test_a_key_fetch_outage_is_a_503_not_a_401(parts, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = parts

    async def down(_token: str) -> AccessClaims:
        raise AccessKeysUnavailableError("down")

    monkeypatch.setattr(dependencies, "verify_access_jwt", down)

    response = client.get("/api/v1/me", headers=_TOKEN)

    assert (response.status_code, response.json()["code"]) == (503, "access_keys_unavailable")


def test_me_without_a_core_row_has_null_profile_and_no_access(parts) -> None:
    client, _ = parts

    assert client.get("/api/v1/me", headers=_TOKEN).json() == {
        "id": _JULES.id,
        "name": "Jules",
        "email": _JULES.email,
        "fullName": None,
        "title": None,
        "whatsapp": None,
        "timeZone": None,
        "slackUserId": None,
        "roles": [],
        "permissions": [],
    }
