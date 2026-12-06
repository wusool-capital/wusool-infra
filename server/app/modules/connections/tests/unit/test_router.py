from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.modules.auth import session
from app.modules.auth.config import GoogleSignInSettings
from app.modules.auth.providers import google_identity
from app.modules.connections import STATE_COOKIE, router
from app.modules.connections.api import router as router_module
from app.modules.connections.application.service import ConnectionService
from app.modules.connections.bootstrap import connection_service
from app.modules.connections.tests.unit.fakes import SCOPES, FakeOAuth, FakeStore, FakeVault
from app.modules.identity import IdentityService, identity_service
from app.modules.identity.api import dependencies
from app.modules.identity.tests.unit.fakes import JULES, FakeProfiles, FakeUsers
from app.modules.utilities.api.problems import install_base_problem_handlers


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, FakeStore, FakeProfiles, FakeOAuth]:
    store, vault, google, profiles = FakeStore(), FakeVault(), FakeOAuth(), FakeProfiles()
    app = FastAPI()
    app.include_router(router)
    install_base_problem_handlers(app)
    app.dependency_overrides[identity_service] = lambda: IdentityService(FakeUsers(), profiles)
    app.dependency_overrides[connection_service] = lambda: ConnectionService(
        store, vault, google, SCOPES
    )
    settings = GoogleSignInSettings(
        google_oauth_client_id="client",
        google_oauth_client_secret=SecretStr("secret"),
        engine_session_secret=SecretStr("s" * 40),
        engine_public_url="http://engine.test",
    )
    monkeypatch.setattr(session, "get_google_sign_in_settings", lambda: settings)
    monkeypatch.setattr(google_identity, "get_google_sign_in_settings", lambda: settings)
    monkeypatch.setattr(dependencies, "session_configured", lambda: True)
    monkeypatch.setattr(
        dependencies, "read_session", lambda cookie: JULES.email if cookie == "ok" else None
    )
    monkeypatch.setattr(router_module, "connect_enabled", lambda: True)
    client = TestClient(app, base_url="http://engine.test", follow_redirects=False)
    client.cookies.set("engine_session", "ok")
    return client, store, profiles, google


def _start(client: TestClient) -> str:
    response = client.get("/api/v1/connections/google/start")
    assert response.status_code == 307
    return parse_qs(urlsplit(response.headers["location"]).query)["state"][0]


def test_a_request_without_a_session_is_401(parts) -> None:
    client, *_ = parts
    client.cookies.clear()

    assert client.get("/api/v1/connections/google").status_code == 401


def test_status_is_not_connected_before_connecting(parts) -> None:
    client, *_ = parts

    body = client.get("/api/v1/connections/google").json()

    assert (body["enabled"], body["connected"]) == (True, False)


def test_start_sends_the_browser_to_google_with_offline_access(parts) -> None:
    client, *_ = parts

    response = client.get("/api/v1/connections/google/start")

    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["access_type"] == ["offline"]
    assert query["redirect_uri"] == ["http://engine.test/api/v1/connections/google/callback"]
    assert "httponly" in response.headers["set-cookie"].lower()


def test_start_asks_for_calendar_write_as_well_as_reading(parts) -> None:
    client, *_ = parts

    response = client.get("/api/v1/connections/google/start")

    scopes = parse_qs(urlsplit(response.headers["location"]).query)["scope"][0].split()
    assert {
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/calendar.readonly",
        "https://www.googleapis.com/auth/calendar.events",
    } <= set(scopes)


def test_start_without_a_core_row_returns_to_settings_with_a_reason(parts) -> None:
    client, _, profiles, _ = parts
    profiles.current = None

    response = client.get("/api/v1/connections/google/start")

    assert response.headers["location"] == "/profile?google=no_account"


def test_a_completed_connect_shows_up_in_status_and_can_be_removed(parts) -> None:
    client, store, *_ = parts
    state = _start(client)

    done = client.get("/api/v1/connections/google/callback", params={"code": "x", "state": state})

    assert done.headers["location"] == "/profile?google=connected"
    body = client.get("/api/v1/connections/google").json()
    assert (body["connected"], body["email"], body["status"]) == (
        True,
        "jules@wusoolcapital.com",
        "connected",
    )
    assert client.delete("/api/v1/connections/google").status_code == 204
    assert store.rows == {}


def test_a_callback_with_the_wrong_state_is_expired(parts) -> None:
    client, store, *_ = parts
    _start(client)

    response = client.get(
        "/api/v1/connections/google/callback",
        params={"code": "x", "state": "forged"},
    )

    assert response.headers["location"] == "/profile?google=expired"
    assert store.rows == {}


def test_a_google_account_that_is_not_theirs_is_refused(parts) -> None:
    client, store, _, google = parts
    google.grant = google.grant.__class__("someone.else@wusoolcapital.com", "r", SCOPES)
    state = _start(client)

    response = client.get(
        "/api/v1/connections/google/callback", params={"code": "x", "state": state}
    )

    assert response.headers["location"] == "/profile?google=wrong_account"
    assert store.rows == {}


def test_a_cancelled_consent_returns_denied(parts) -> None:
    client, *_ = parts

    response = client.get("/api/v1/connections/google/callback", params={"error": "access_denied"})

    assert response.headers["location"] == "/profile?google=denied"


def test_connecting_is_503_until_it_is_switched_on(parts, monkeypatch: pytest.MonkeyPatch) -> None:
    client, *_ = parts
    monkeypatch.setattr(router_module, "connect_enabled", lambda: False)

    response = client.get("/api/v1/connections/google/start")

    assert (response.status_code, response.json()["code"]) == (503, "connect_disabled")


def test_the_state_cookie_name_is_the_one_the_worker_forwards() -> None:
    assert STATE_COOKIE == "engine_connect"
