"""Scribe's connect flow: a session-authenticated start, a single-use ticket for the browser,
then the same consent and checks as the Engine's flow."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.modules.auth import session
from app.modules.auth.config import GoogleSignInSettings
from app.modules.auth.providers import google_identity
from app.modules.connections import desktop_router
from app.modules.connections.api import desktop as desktop_module
from app.modules.connections.application.service import ConnectionService
from app.modules.connections.bootstrap import connection_service
from app.modules.connections.tests.unit.fakes import SCOPES, FakeOAuth, FakeStore, FakeVault
from app.modules.identity import IdentityService, identity_service
from app.modules.identity.api import dependencies
from app.modules.identity.tests.unit.fakes import JULES, FakeProfiles, FakeUsers

_BASE = "https://scribe.test"
_SESSION = {"X-Scribe-Session": "ok"}


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, FakeStore, FakeProfiles, FakeOAuth]:
    store, vault, google, profiles = FakeStore(), FakeVault(), FakeOAuth(), FakeProfiles()
    app = FastAPI()
    app.include_router(desktop_router)
    app.dependency_overrides[identity_service] = lambda: IdentityService(FakeUsers(), profiles)
    app.dependency_overrides[connection_service] = lambda: ConnectionService(
        store, vault, google, SCOPES
    )
    settings = GoogleSignInSettings(
        google_oauth_client_id="client",
        google_oauth_client_secret=SecretStr("secret"),
        engine_session_secret=SecretStr("s" * 40),
        scribe_public_url=_BASE,
    )
    for module in (session, google_identity, dependencies):
        monkeypatch.setattr(module, "get_google_sign_in_settings", lambda: settings)
    valid = session.issue_scribe_session(JULES.email).token
    _SESSION["X-Scribe-Session"] = valid
    monkeypatch.setattr(desktop_module, "connect_enabled", lambda: True)
    client = TestClient(app, base_url=_BASE, follow_redirects=False)
    return client, store, profiles, google


def _ticket_url(client: TestClient) -> str:
    response = client.post("/desktop/connections/google/start", headers=_SESSION)
    assert response.status_code == 200
    return response.json()["url"]


def _begin(client: TestClient) -> str:
    url = urlsplit(_ticket_url(client))
    response = client.get(f"{url.path}?{url.query}")
    assert response.status_code == 307
    return parse_qs(urlsplit(response.headers["location"]).query)["state"][0]


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", ""), ("post", "/start"), ("delete", "")],
)
def test_session_routes_need_a_session(parts, method: str, path: str) -> None:
    client, *_ = parts

    response = getattr(client, method)(f"/desktop/connections/google{path}")

    assert response.status_code == 401
    assert response.json() == {"detail": {"code": "sign_in_required"}}


def test_status_reports_disabled_without_failing(parts, monkeypatch) -> None:
    client, *_ = parts
    monkeypatch.setattr(desktop_module, "connect_enabled", lambda: False)

    response = client.get("/desktop/connections/google", headers=_SESSION)

    assert response.json() == {
        "enabled": False,
        "connected": False,
        "status": None,
        "email": None,
        "issue": None,
    }


def test_start_is_refused_when_disabled_or_without_a_core_row(parts, monkeypatch) -> None:
    client, _, profiles, _ = parts
    profiles.current = None

    no_account = client.post("/desktop/connections/google/start", headers=_SESSION)
    monkeypatch.setattr(desktop_module, "connect_enabled", lambda: False)
    disabled = client.post("/desktop/connections/google/start", headers=_SESSION)

    assert (no_account.status_code, no_account.json()) == (409, {"detail": {"code": "no_account"}})
    assert (disabled.status_code, disabled.json()) == (
        503,
        {"detail": {"code": "connect_disabled"}},
    )


def test_begin_sends_the_browser_to_google_with_the_scribe_callback(parts) -> None:
    client, *_ = parts
    url = urlsplit(_ticket_url(client))

    response = client.get(f"{url.path}?{url.query}")

    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["redirect_uri"] == [f"{_BASE}/desktop/connections/google/callback"]
    assert "https://www.googleapis.com/auth/calendar.events" in query["scope"][0].split()
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "path=/desktop/connections" in cookie


def test_a_ticket_works_once_and_a_bad_one_is_refused(parts) -> None:
    client, *_ = parts
    url = urlsplit(_ticket_url(client))

    first = client.get(f"{url.path}?{url.query}")
    again = client.get(f"{url.path}?{url.query}")
    forged = client.get("/desktop/connections/google/begin", params={"ticket": "nope"})

    assert first.status_code == 307
    assert again.status_code == 400 and "expired" in again.text
    assert forged.status_code == 400


def test_an_expired_ticket_is_refused(parts) -> None:
    client, *_ = parts
    stale = session.issue_connect_ticket(JULES.email, now=datetime.now(UTC) - timedelta(minutes=6))

    response = client.get("/desktop/connections/google/begin", params={"ticket": stale})

    assert response.status_code == 400 and "expired" in response.text


def test_a_completed_connect_shows_in_status_and_can_be_removed(parts) -> None:
    client, store, *_ = parts
    state = _begin(client)

    done = client.get("/desktop/connections/google/callback", params={"code": "x", "state": state})

    assert done.status_code == 200 and "You can return to Scribe" in done.text
    body = client.get("/desktop/connections/google", headers=_SESSION).json()
    assert (body["connected"], body["email"], body["status"]) == (
        True,
        "jules@wusoolcapital.com",
        "connected",
    )
    assert client.delete("/desktop/connections/google", headers=_SESSION).status_code == 204
    assert store.rows == {}


def test_another_google_account_or_a_forged_state_connects_nothing(parts) -> None:
    client, store, _, google = parts
    google.grant = google.grant.__class__("someone.else@wusoolcapital.com", "r", SCOPES)
    state = _begin(client)

    wrong = client.get("/desktop/connections/google/callback", params={"code": "x", "state": state})
    forged = client.get(
        "/desktop/connections/google/callback", params={"code": "x", "state": "forged"}
    )

    assert wrong.status_code == 400 and "Wrong Google account" in wrong.text
    assert forged.status_code == 400 and "expired" in forged.text
    assert store.rows == {}


def test_missing_scopes_and_a_denial_are_explained(parts) -> None:
    client, store, _, google = parts
    google.grant = google.grant.__class__("jules@wusoolcapital.com", "r", frozenset({"gmail"}))
    state = _begin(client)

    missing = client.get(
        "/desktop/connections/google/callback", params={"code": "x", "state": state}
    )
    denied = client.get("/desktop/connections/google/callback", params={"error": "access_denied"})

    assert missing.status_code == 400 and "Gmail and Calendar" in missing.text
    assert denied.status_code == 400 and "allow access in Google" in denied.text
    assert store.rows == {}
