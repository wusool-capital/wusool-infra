"""`require_desktop_caller`: a Scribe session, or the shared key until its cutoff date,
on every desktop route. No database: the identity lookup is faked."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from httpx import Response
from starlette.routing import BaseRoute

from app.modules.auth import get_google_sign_in_settings, issue_scribe_session
from app.modules.identity import IdentityService, SignedInUser, identity_service
from app.modules.meetings.api import auth as desktop_auth
from app.modules.meetings.api.router import router as desktop_router
from app.modules.meetings.api.verify import router as verify_router
from app.modules.meetings.config import get_settings

_KEY = "test-desktop-api-key"  # matches conftest.py's DESKTOP_API_KEY default
_CUTOFF = date(2026, 12, 31)
_MEMBER = SignedInUser(id="rec-1", name="Jules", email="jules@wusoolcapital.com")


@dataclass
class _Users:
    members: dict[str, SignedInUser]

    async def member_by_email(self, email: str) -> SignedInUser | None:
        return self.members.get(email)


class _Profiles:
    async def find(self, user: SignedInUser) -> None:
        return None

    async def permission_codes(self, core_user_id: UUID) -> frozenset[str]:
        return frozenset()


@pytest.fixture(autouse=True)
def _session_secret(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ENGINE_SESSION_SECRET", "s" * 40)
    monkeypatch.setenv("DESKTOP_API_KEY_ACCEPTED_UNTIL", _CUTOFF.isoformat())
    get_google_sign_in_settings.cache_clear()
    get_settings.cache_clear()
    yield
    get_google_sign_in_settings.cache_clear()
    get_settings.cache_clear()


def _client(today: date, members: dict[str, SignedInUser] | None = None) -> TestClient:
    users = _Users(members if members is not None else {_MEMBER.email: _MEMBER})
    app = FastAPI()
    app.include_router(verify_router)
    app.dependency_overrides[identity_service] = lambda: IdentityService(users, _Profiles())
    app.dependency_overrides[desktop_auth.today_utc] = lambda: today
    return TestClient(app)


def _session() -> str:
    return issue_scribe_session(_MEMBER.email).token


def _refused(response: Response) -> bool:
    return response.status_code == 401 and response.json() == {
        "detail": {"code": "sign_in_required"}
    }


def test_a_session_is_accepted() -> None:
    response = _client(date(2027, 6, 1)).get(
        "/desktop/verify", headers={"X-Scribe-Session": _session()}
    )
    assert response.status_code == 200


def test_the_key_is_accepted_up_to_the_cutoff_day() -> None:
    response = _client(_CUTOFF).get("/desktop/verify", headers={"Authorization": f"Bearer {_KEY}"})
    assert response.status_code == 200


def test_the_key_is_refused_after_the_cutoff_day() -> None:
    response = _client(date(2027, 1, 1)).get(
        "/desktop/verify", headers={"Authorization": f"Bearer {_KEY}"}
    )
    assert _refused(response)


def test_the_key_is_refused_once_no_cutoff_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DESKTOP_API_KEY_ACCEPTED_UNTIL")
    get_settings.cache_clear()
    response = _client(date(2026, 1, 1)).get(
        "/desktop/verify", headers={"Authorization": f"Bearer {_KEY}"}
    )
    assert _refused(response)


def test_a_wrong_key_is_refused() -> None:
    response = _client(_CUTOFF).get("/desktop/verify", headers={"Authorization": "Bearer nope"})
    assert _refused(response)


def test_a_bad_session_is_refused_even_with_a_valid_key() -> None:
    response = _client(_CUTOFF).get(
        "/desktop/verify",
        headers={"X-Scribe-Session": "not-a-token", "Authorization": f"Bearer {_KEY}"},
    )
    assert _refused(response)


def test_no_credentials_are_refused() -> None:
    assert _refused(_client(_CUTOFF).get("/desktop/verify"))


def test_a_deactivated_member_is_refused() -> None:
    response = _client(date(2027, 6, 1), members={}).get(
        "/desktop/verify", headers={"X-Scribe-Session": _session()}
    )
    assert _refused(response)


def _depends_on(route: APIRoute, target: object) -> bool:
    pending = list(route.dependant.dependencies)
    while pending:
        dependant = pending.pop()
        if dependant.call is target:
            return True
        pending.extend(dependant.dependencies)
    return False


def _api_routes(routes: Sequence[BaseRoute]) -> Iterator[APIRoute]:
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        # FastAPI keeps an included router whole; its own routes carry their dependencies.
        nested = getattr(route, "original_router", None)
        if nested is not None:
            yield from _api_routes(nested.routes)


def test_every_desktop_route_requires_a_desktop_caller() -> None:
    routes = list(_api_routes(desktop_router.routes))
    assert len(routes) >= 10
    unguarded = [
        route.path
        for route in routes
        if not _depends_on(route, desktop_auth.require_desktop_caller)
    ]
    assert unguarded == []


def test_blank_settings_mean_no_key_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DESKTOP_API_KEY_ACCEPTED_UNTIL", " ")
    monkeypatch.setenv("DESKTOP_API_KEY", "")
    get_settings.cache_clear()
    settings = get_settings()
    assert (settings.desktop_api_key, settings.desktop_api_key_accepted_until) == (None, None)
