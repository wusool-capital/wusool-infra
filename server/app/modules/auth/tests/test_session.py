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


def _use_scribe(monkeypatch: pytest.MonkeyPatch, *, days: int = 30) -> None:
    settings = GoogleSignInSettings(
        engine_session_secret=SecretStr(_SECRET), scribe_session_days=days
    )
    monkeypatch.setattr(session, "get_google_sign_in_settings", lambda: settings)


def test_a_scribe_session_lasts_thirty_days(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_scribe(monkeypatch)
    now = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)

    issued = session.issue_scribe_session("Jules@WusoolCapital.com", now=now)

    assert issued.expires_at == now + timedelta(days=30)
    assert issued.email == "jules@wusoolcapital.com"


def test_a_scribe_session_round_trips(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_scribe(monkeypatch)
    issued = session.issue_scribe_session("jules@wusoolcapital.com")

    read = session.read_scribe_session(issued.token)

    assert read is not None
    assert (read.email, read.expires_at) == (issued.email, issued.expires_at)


def test_an_expired_scribe_session_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_scribe(monkeypatch, days=1)
    long_ago = datetime.now(UTC) - timedelta(days=2)

    issued = session.issue_scribe_session("jules@wusoolcapital.com", now=long_ago)

    assert session.read_scribe_session(issued.token) is None


def test_engine_and_scribe_tokens_do_not_stand_in_for_each_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_scribe(monkeypatch)
    engine = session.issue_session("jules@wusoolcapital.com")
    scribe = session.issue_scribe_session("jules@wusoolcapital.com").token
    login = session.issue_login_code("jules@wusoolcapital.com", "c" * 43)

    assert session.read_scribe_session(engine) is None
    assert session.read_session(scribe) is None
    assert session.read_scribe_session(login) is None
    assert session.read_login_code(scribe) is None


def test_a_login_code_carries_the_challenge_and_expires_in_a_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_scribe(monkeypatch)
    code = session.issue_login_code("Jules@WusoolCapital.com", "c" * 43)
    stale = session.issue_login_code(
        "jules@wusoolcapital.com", "c" * 43, now=datetime.now(UTC) - timedelta(seconds=61)
    )

    read = session.read_login_code(code)

    assert read is not None
    assert (read.email, read.code_challenge) == ("jules@wusoolcapital.com", "c" * 43)
    assert session.read_login_code(stale) is None


def test_a_login_code_works_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_scribe(monkeypatch)
    code = session.issue_login_code("jules@wusoolcapital.com", "c" * 43)

    assert session.read_login_code(code) is not None
    assert session.read_login_code(code) is None


def test_the_dev_allowlist_is_off_when_app_env_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    settings = GoogleSignInSettings(_env_file=None, engine_sign_in_extra_emails="dev@gmail.com")

    assert settings.extra_sign_in_emails == frozenset()


def test_extra_sign_in_emails_apply_only_outside_production() -> None:
    dev = GoogleSignInSettings(app_env="development", engine_sign_in_extra_emails="Dev@Gmail.com")
    prod = GoogleSignInSettings(app_env="production", engine_sign_in_extra_emails="dev@gmail.com")

    assert dev.extra_sign_in_emails == frozenset({"dev@gmail.com"})
    assert prod.extra_sign_in_emails == frozenset()
