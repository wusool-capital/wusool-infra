from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr, ValidationError

from app.modules.auth import session
from app.modules.auth.config import GoogleSignInSettings

_SECRET = "s" * 40


def _use(monkeypatch: pytest.MonkeyPatch, *, hours: int = 8, public_url: str | None = None) -> None:
    settings = GoogleSignInSettings(
        engine_session_secret=SecretStr(_SECRET),
        engine_session_hours=hours,
        engine_public_url=public_url,
    )
    monkeypatch.setattr(session, "get_google_sign_in_settings", lambda: settings)


def test_a_session_round_trips_to_the_lowercased_email(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch)

    assert session.read_session(session.issue_session("Jules@WusoolCapital.com")) == (
        "jules@wusoolcapital.com"
    )


def test_an_expired_session_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, hours=1)
    long_ago = datetime.now(UTC) - timedelta(hours=2)

    assert (
        session.read_session(session.issue_session("jules@wusoolcapital.com", now=long_ago)) is None
    )


def test_a_tampered_or_foreign_session_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch)
    token = session.issue_session("jules@wusoolcapital.com")
    forged = jwt.encode(
        {"sub": "hugo@wusoolcapital.com", "exp": datetime.now(UTC) + timedelta(hours=1)},
        "another-secret-another-secret-another",
        "HS256",
    )

    assert session.read_session(token + "x") is None
    assert session.read_session(forged) is None
    assert session.read_session("not-a-token") is None


def test_without_a_secret_nothing_is_issued_or_read(monkeypatch: pytest.MonkeyPatch) -> None:
    unset = GoogleSignInSettings(engine_session_secret=None)
    monkeypatch.setattr(session, "get_google_sign_in_settings", lambda: unset)

    assert not session.session_configured()
    assert session.read_session("anything") is None
    with pytest.raises(RuntimeError):
        session.issue_session("jules@wusoolcapital.com")


def test_a_short_secret_is_rejected() -> None:
    with pytest.raises(ValidationError):
        GoogleSignInSettings(engine_session_secret=SecretStr("short"))


def test_the_cookie_is_secure_only_for_an_https_address(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, public_url="https://engine.example.com/")

    assert session.cookie_secure()
    assert session.public_base_url() == "https://engine.example.com"

    _use(monkeypatch, public_url="http://localhost:5173")

    assert not session.cookie_secure()
