import base64
import hashlib
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.modules.auth import GoogleIdentity, GoogleSignInError, session
from app.modules.auth.config import GoogleSignInSettings
from app.modules.auth.providers import google_identity
from app.modules.identity import IdentityService, SignedInUser, desktop_router, identity_service
from app.modules.identity.api import dependencies, desktop_sign_in
from app.modules.identity.tests.unit.fakes import JULES, FakeProfiles

_BASE = "https://toolkit.test"
_CALLBACK = f"{_BASE}/desktop/auth/google/callback"
_VERIFIER = "v" * 64
_CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(_VERIFIER.encode()).digest()).rstrip(b"=").decode()
)
_APP_STATE = "app-state-0123456789"
_PORT = 53682


class _Users:
    def __init__(self) -> None:
        self.members = {JULES.email: JULES}

    async def member_by_email(self, email: str) -> SignedInUser | None:
        return self.members.get(email)


def _settings(**overrides: object) -> GoogleSignInSettings:
    values: dict[str, object] = {
        "google_oauth_client_id": "client",
        "google_oauth_client_secret": SecretStr("secret"),
        "engine_session_secret": SecretStr("s" * 40),
        "scribe_public_url": _BASE,
        "app_env": "production",
    }
    values.update(overrides)
    return GoogleSignInSettings.model_validate(values)


def _use(monkeypatch: pytest.MonkeyPatch, settings: GoogleSignInSettings) -> None:
    for module in (session, google_identity, desktop_sign_in, dependencies):
        monkeypatch.setattr(module, "get_google_sign_in_settings", lambda: settings)


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, _Users]:
    users = _Users()
    app = FastAPI()
    app.include_router(desktop_router)
    app.dependency_overrides[identity_service] = lambda: IdentityService(users, FakeProfiles())
    _use(monkeypatch, _settings())
    return TestClient(app, base_url=_BASE, follow_redirects=False), users


def _fake_google(
    monkeypatch: pytest.MonkeyPatch, email: str = JULES.email, error: bool = False
) -> None:
    async def identity(code: str, *, redirect_uri: str, nonce: str) -> GoogleIdentity:
        assert (code, redirect_uri) == ("good-code", _CALLBACK)
        if error:
            raise GoogleSignInError("refused")
        return GoogleIdentity(email=email, sub="g-1", name=None)

    monkeypatch.setattr(desktop_sign_in, "google_identity_from_code", identity)


def _start(client: TestClient) -> str:
    response = client.get(
        "/desktop/auth/google/start",
        params={"port": _PORT, "state": _APP_STATE, "code_challenge": _CHALLENGE},
    )
    assert response.status_code == 307
    return parse_qs(urlsplit(response.headers["location"]).query)["state"][0]


def _callback(client: TestClient, google_state: str, **params: str) -> dict[str, str]:
    response = client.get(
        "/desktop/auth/google/callback",
        params={"code": "good-code", "state": google_state, **params},
    )
    assert response.status_code == 302
    location = urlsplit(response.headers["location"])
    assert (location.scheme, location.netloc, location.path) == (
        "http",
        f"127.0.0.1:{_PORT}",
        "/callback",
    )
    return {key: values[0] for key, values in parse_qs(location.query).items()}


def _sign_in(client: TestClient, monkeypatch: pytest.MonkeyPatch, email: str = JULES.email) -> str:
    _fake_google(monkeypatch, email=email)
    back = _callback(client, _start(client))
    response = client.post(
        "/desktop/auth/token", json={"code": back["code"], "code_verifier": _VERIFIER}
    )
    assert response.status_code == 200
    return response.json()["session"]


def test_start_sends_the_browser_to_google_with_a_signed_state_cookie(parts) -> None:
    client, _ = parts

    response = client.get(
        "/desktop/auth/google/start",
        params={"port": _PORT, "state": _APP_STATE, "code_challenge": _CHALLENGE},
    )

    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["redirect_uri"] == [_CALLBACK]
    assert query["hd"] == ["wusoolcapital.com"]
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie


@pytest.mark.parametrize(
    "params",
    [
        {"port": 80, "state": _APP_STATE, "code_challenge": _CHALLENGE},
        {"port": _PORT, "state": "short", "code_challenge": _CHALLENGE},
        {"port": _PORT, "state": _APP_STATE, "code_challenge": "not+base64url"},
    ],
)
def test_start_refuses_bad_parameters(parts, params: dict[str, object]) -> None:
    client, _ = parts

    assert client.get("/desktop/auth/google/start", params=params).status_code == 422


def test_start_is_unavailable_without_a_public_url(parts, monkeypatch) -> None:
    client, _ = parts
    _use(monkeypatch, _settings(scribe_public_url=None))

    response = client.get(
        "/desktop/auth/google/start",
        params={"port": _PORT, "state": _APP_STATE, "code_challenge": _CHALLENGE},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": {"code": "sign_in_unavailable"}}


def test_a_member_signs_in_and_gets_a_thirty_day_session(parts, monkeypatch) -> None:
    client, _ = parts
    _fake_google(monkeypatch)

    back = _callback(client, _start(client))
    assert back["state"] == _APP_STATE
    response = client.post(
        "/desktop/auth/token", json={"code": back["code"], "code_verifier": _VERIFIER}
    )

    body = response.json()
    assert body["user"] == {"name": JULES.name, "email": JULES.email}
    expires = datetime.fromisoformat(body["expires_at"])
    assert timedelta(days=6) < expires - datetime.now(UTC) <= timedelta(days=7)
    me = client.get("/desktop/auth/me", headers={"X-Scribe-Session": body["session"]})
    assert me.json() == {"name": JULES.name, "email": JULES.email}


def test_a_wrong_verifier_cannot_use_the_code(parts, monkeypatch) -> None:
    client, _ = parts
    _fake_google(monkeypatch)
    back = _callback(client, _start(client))

    response = client.post(
        "/desktop/auth/token", json={"code": back["code"], "code_verifier": "w" * 64}
    )

    assert response.status_code == 400
    assert response.json() == {"detail": {"code": "invalid_code"}}


def test_a_non_member_is_sent_back_with_not_member(parts, monkeypatch) -> None:
    client, _ = parts
    _fake_google(monkeypatch, email="stranger@wusoolcapital.com")

    back = _callback(client, _start(client))

    assert back == {"error": "not_member", "state": _APP_STATE}


def test_a_google_refusal_is_sent_back_as_google_failed(parts, monkeypatch) -> None:
    client, _ = parts
    _fake_google(monkeypatch, error=True)

    assert _callback(client, _start(client))["error"] == "google_failed"


def test_a_mismatched_state_is_sent_back_as_expired(parts, monkeypatch) -> None:
    client, _ = parts
    _fake_google(monkeypatch)
    _start(client)

    assert _callback(client, "someone-elses-state")["error"] == "expired"


def test_a_callback_without_the_cookie_shows_a_page_and_redirects_nowhere(parts) -> None:
    client, _ = parts

    response = client.get(
        "/desktop/auth/google/callback", params={"code": "good-code", "state": "x"}
    )

    assert response.status_code == 400
    assert "location" not in response.headers


def test_an_allowlisted_developer_signs_in_only_in_development(parts, monkeypatch) -> None:
    client, _ = parts
    _use(monkeypatch, _settings(app_env="development", engine_sign_in_extra_emails="dev@gmail.com"))
    token = _sign_in(client, monkeypatch, email="dev@gmail.com")
    assert client.get("/desktop/auth/me", headers={"X-Scribe-Session": token}).json() == {
        "name": "dev",
        "email": "dev@gmail.com",
    }

    _use(monkeypatch, _settings(app_env="production", engine_sign_in_extra_emails="dev@gmail.com"))
    _fake_google(monkeypatch, email="dev@gmail.com")
    assert _callback(client, _start(client))["error"] == "not_member"


def test_a_fresh_session_is_kept_and_an_old_one_is_renewed(parts, monkeypatch) -> None:
    client, _ = parts
    fresh = _sign_in(client, monkeypatch)
    old = session.issue_scribe_session(JULES.email, now=datetime.now(UTC) - timedelta(days=5)).token

    kept = client.post("/desktop/auth/refresh", headers={"X-Scribe-Session": fresh}).json()
    renewed = client.post("/desktop/auth/refresh", headers={"X-Scribe-Session": old}).json()

    assert kept["session"] == fresh
    assert renewed["session"] != old
    assert datetime.fromisoformat(renewed["expires_at"]) - datetime.now(UTC) > timedelta(days=6)


def test_a_session_idle_for_more_than_seven_days_asks_for_sign_in(parts, monkeypatch) -> None:
    client, _ = parts
    _sign_in(client, monkeypatch)
    idle = session.issue_scribe_session(
        JULES.email, now=datetime.now(UTC) - timedelta(days=8)
    ).token

    for response in (
        client.post("/desktop/auth/refresh", headers={"X-Scribe-Session": idle}),
        client.get("/desktop/auth/me", headers={"X-Scribe-Session": idle}),
    ):
        assert response.status_code == 401
        assert response.json() == {"detail": {"code": "sign_in_required"}}


def test_a_deactivated_member_or_bad_session_must_sign_in_again(parts, monkeypatch) -> None:
    client, users = parts
    token = _sign_in(client, monkeypatch)
    users.members.clear()

    for headers in ({"X-Scribe-Session": token}, {"X-Scribe-Session": "junk"}, {}):
        response = client.get("/desktop/auth/me", headers=headers)
        assert response.status_code == 401
        assert response.json() == {"detail": {"code": "sign_in_required"}}


def test_an_engine_cookie_session_is_not_a_scribe_session(parts) -> None:
    client, _ = parts
    engine = session.issue_session(JULES.email)

    response = client.get("/desktop/auth/me", headers={"X-Scribe-Session": engine})

    assert response.status_code == 401
