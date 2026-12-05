from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.modules.auth import GoogleIdentity, GoogleSignInError, session
from app.modules.auth.config import GoogleSignInSettings
from app.modules.auth.providers import google_identity
from app.modules.identity import (
    IdentityService,
    SignedInUser,
    identity_service,
    router,
    write_context,
)
from app.modules.identity.api import dependencies, sign_in
from app.modules.identity.tests.unit.fakes import JULES, FakeProfiles, FakeUnit
from app.modules.utilities.api.problems import install_base_problem_handlers


class _Users:
    def __init__(self) -> None:
        self.members = {JULES.email: JULES}

    async def member_by_email(self, email: str) -> SignedInUser | None:
        return self.members.get(email)


_CALLBACK = "http://engine.test/api/v1/auth/google/callback"


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, _Users]:
    reader = _Users()
    app = FastAPI()
    app.include_router(router)
    install_base_problem_handlers(app)
    profiles = FakeProfiles()
    app.dependency_overrides[identity_service] = lambda: IdentityService(reader, profiles)
    app.dependency_overrides[write_context] = lambda: FakeUnit(profiles=profiles)
    monkeypatch.setattr(
        dependencies, "get_settings", lambda: SimpleNamespace(enforce_permissions=False)
    )
    settings = GoogleSignInSettings(
        google_oauth_client_id="client",
        google_oauth_client_secret=SecretStr("secret"),
        engine_session_secret=SecretStr("s" * 40),
        engine_public_url="http://engine.test",
    )
    monkeypatch.setattr(session, "get_google_sign_in_settings", lambda: settings)
    monkeypatch.setattr(google_identity, "get_google_sign_in_settings", lambda: settings)
    monkeypatch.setattr(dependencies, "access_configured", lambda: False)
    return TestClient(app, base_url="http://engine.test", follow_redirects=False), reader


def _fake_google(
    monkeypatch: pytest.MonkeyPatch, email: str = JULES.email, error: bool = False
) -> None:
    async def identity(code: str, *, redirect_uri: str, nonce: str) -> GoogleIdentity:
        assert (code, redirect_uri) == ("good-code", _CALLBACK)
        if error:
            raise GoogleSignInError("refused")
        return GoogleIdentity(email=email, sub="g-1", name="Jules")

    monkeypatch.setattr(sign_in, "google_identity_from_code", identity)


def _login(client: TestClient, next_path: str | None = None) -> str:
    response = client.get(
        "/api/v1/auth/google/login", params={"next": next_path} if next_path else {}
    )
    assert response.status_code == 307
    return parse_qs(urlsplit(response.headers["location"]).query)["state"][0]


def test_login_sends_the_browser_to_google_with_a_state_cookie(parts) -> None:
    client, _ = parts

    response = client.get("/api/v1/auth/google/login")

    location = urlsplit(response.headers["location"])
    query = parse_qs(location.query)
    assert location.netloc == "accounts.google.com"
    assert query["redirect_uri"] == [_CALLBACK]
    assert "httponly" in response.headers["set-cookie"].lower()


def test_login_is_503_until_google_sign_in_is_set_up(
    parts, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = parts
    off = GoogleSignInSettings(engine_session_secret=None, google_oauth_client_id=None)
    monkeypatch.setattr(session, "get_google_sign_in_settings", lambda: off)
    monkeypatch.setattr(google_identity, "get_google_sign_in_settings", lambda: off)

    response = client.get("/api/v1/auth/google/login")

    assert (response.status_code, response.json()["code"]) == (503, "google_disabled")


def test_a_google_sign_in_opens_a_session_that_the_api_accepts(
    parts, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = parts
    _fake_google(monkeypatch)
    state = _login(client, "/buyers")

    response = client.get(
        "/api/v1/auth/google/callback", params={"code": "good-code", "state": state}
    )

    assert (response.status_code, response.headers["location"]) == (303, "/buyers")
    me = client.get("/api/v1/me")
    assert (me.status_code, me.json()["email"]) == (200, JULES.email)


def test_an_unknown_person_gets_no_session(parts, monkeypatch: pytest.MonkeyPatch) -> None:
    client, reader = parts
    reader.members.clear()
    _fake_google(monkeypatch)
    state = _login(client)

    response = client.get(
        "/api/v1/auth/google/callback", params={"code": "good-code", "state": state}
    )

    assert response.headers["location"] == "/signed-out?reason=unknown_user"
    assert client.get("/api/v1/me").status_code == 401


def test_a_suspended_person_loses_the_session_on_the_next_request(
    parts, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, reader = parts
    _fake_google(monkeypatch)
    state = _login(client)
    client.get("/api/v1/auth/google/callback", params={"code": "good-code", "state": state})

    reader.members.clear()

    assert client.get("/api/v1/me").status_code == 403


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"code": "good-code", "state": "forged"}, "expired"),
        ({"error": "access_denied"}, "denied"),
        ({}, "expired"),
    ],
)
def test_a_callback_that_does_not_match_the_sign_in_is_refused(
    parts, params: dict[str, str], expected: str
) -> None:
    client, _ = parts
    _login(client)

    response = client.get("/api/v1/auth/google/callback", params=params)

    assert response.headers["location"] == f"/signed-out?reason={expected}"


def test_a_token_google_rejects_is_a_failed_sign_in(parts, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = parts
    _fake_google(monkeypatch, error=True)
    state = _login(client)

    response = client.get(
        "/api/v1/auth/google/callback", params={"code": "good-code", "state": state}
    )

    assert response.headers["location"] == "/signed-out?reason=failed"


@pytest.mark.parametrize("target", ["//evil.example.com", "https://evil.example.com", "/api/v1/me"])
def test_the_return_path_never_leaves_the_app(
    parts, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    client, _ = parts
    _fake_google(monkeypatch)
    state = _login(client, target)

    response = client.get(
        "/api/v1/auth/google/callback", params={"code": "good-code", "state": state}
    )

    assert response.headers["location"] == "/"


def test_a_forged_session_cookie_is_401(parts) -> None:
    client, _ = parts

    response = client.get("/api/v1/me", cookies={"engine_session": "forged"})

    assert (response.status_code, response.json()["code"]) == (401, "unauthenticated")


def test_logout_clears_the_session(parts, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = parts
    _fake_google(monkeypatch)
    state = _login(client)
    client.get("/api/v1/auth/google/callback", params={"code": "good-code", "state": state})

    response = client.post("/api/v1/auth/logout")

    assert (response.status_code, response.json()) == (
        200,
        {"logoutUrl": "/signed-out?reason=signed_out"},
    )
    assert client.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize(
    "target",
    [
        "/\evil.example.com",
        "/api",
        "/\t/evil.example.com",
        "/\n/evil.example.com",
        "/\x7f/evil.example.com",
    ],
)
def test_backslash_control_and_bare_api_return_paths_are_refused(
    parts, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    client, _ = parts
    _fake_google(monkeypatch)
    state = _login(client, target)

    response = client.get(
        "/api/v1/auth/google/callback", params={"code": "good-code", "state": state}
    )

    assert response.headers["location"] == "/"
