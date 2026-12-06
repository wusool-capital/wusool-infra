import json
import time
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from pydantic import SecretStr

from app.modules.auth.config import GoogleSignInSettings
from app.modules.auth.providers import google_identity
from app.modules.auth.providers.google_identity import (
    GoogleSignInError,
    google_authorize_url,
    google_identity_from_code,
    google_sign_in_configured,
)

_CLIENT = "client-id.apps.googleusercontent.com"
_NONCE = "nonce-1"
_KID = "test-key"
_REDIRECT = "https://engine.example.com/api/v1/auth/google/callback"


class _Keys:
    """Stands in for PyJWKClient."""

    def __init__(self, key: jwt.PyJWK) -> None:
        self.key = key

    def get_signing_key_from_jwt(self, _token: str) -> jwt.PyJWK:
        return self.key


@pytest.fixture(scope="module")
def private_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch, private_key: rsa.RSAPrivateKey) -> None:
    settings = GoogleSignInSettings(
        google_oauth_client_id=_CLIENT, google_oauth_client_secret=SecretStr("secret")
    )
    monkeypatch.setattr(google_identity, "get_google_sign_in_settings", lambda: settings)
    jwk = {**json.loads(RSAAlgorithm.to_jwk(private_key.public_key())), "kid": _KID}
    keys = _Keys(jwt.PyJWK.from_dict(jwk))
    monkeypatch.setattr(google_identity, "_key_client", lambda: keys)


def _id_token(private_key: rsa.RSAPrivateKey, **overrides: object) -> str:
    claims: dict[str, object] = {
        "sub": "g-1",
        "email": "Jules@WusoolCapital.com",
        "email_verified": True,
        "hd": "wusoolcapital.com",
        "name": "Jules",
        "nonce": _NONCE,
        "aud": _CLIENT,
        "iss": "https://accounts.google.com",
        "exp": int(time.time()) + 300,
    }
    claims.update(overrides)
    payload = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(payload, private_key, "RS256", headers={"kid": _KID})


async def _sign_in(monkeypatch: pytest.MonkeyPatch, token: str) -> google_identity.GoogleIdentity:
    async def exchange(_code: str, _redirect_uri: str) -> google_identity._TokenReply:
        return google_identity._TokenReply(id_token=token)

    monkeypatch.setattr(google_identity, "_exchange_code", exchange)
    return await google_identity_from_code("code", redirect_uri=_REDIRECT, nonce=_NONCE)


async def test_a_valid_token_yields_the_lowercased_email(
    monkeypatch: pytest.MonkeyPatch, private_key: rsa.RSAPrivateKey
) -> None:
    identity = await _sign_in(monkeypatch, _id_token(private_key))

    assert (identity.email, identity.sub, identity.name) == (
        "jules@wusoolcapital.com",
        "g-1",
        "Jules",
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"hd": None},
        {"hd": "gmail.com", "email": "someone@gmail.com"},
        {"email": "jules@other.com"},
        {"email_verified": False},
        {"nonce": "another"},
        {"aud": "someone-elses-client"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 10},
    ],
)
async def test_a_token_that_does_not_belong_to_this_sign_in_is_refused(
    monkeypatch: pytest.MonkeyPatch, private_key: rsa.RSAPrivateKey, overrides: dict[str, object]
) -> None:
    with pytest.raises(GoogleSignInError):
        await _sign_in(monkeypatch, _id_token(private_key, **overrides))


async def test_a_token_signed_with_another_key_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    with pytest.raises(GoogleSignInError):
        await _sign_in(monkeypatch, _id_token(other))


def test_the_authorize_url_carries_the_client_state_nonce_and_domain_hint() -> None:
    url = urlsplit(google_authorize_url(state="s", nonce="n", redirect_uri=_REDIRECT))
    query = {key: values[0] for key, values in parse_qs(url.query).items()}

    assert url.netloc == "accounts.google.com"
    assert query["client_id"] == _CLIENT
    assert (query["state"], query["nonce"], query["hd"]) == ("s", "n", "wusoolcapital.com")
    assert query["redirect_uri"] == _REDIRECT


def test_sign_in_is_configured_only_with_a_client_id_and_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert google_sign_in_configured()

    unset = GoogleSignInSettings(google_oauth_client_id=None, google_oauth_client_secret=None)
    monkeypatch.setattr(google_identity, "get_google_sign_in_settings", lambda: unset)

    assert not google_sign_in_configured()


async def test_a_grant_carries_the_refresh_token_and_granted_scopes(
    monkeypatch: pytest.MonkeyPatch, private_key: rsa.RSAPrivateKey
) -> None:
    async def exchange(_code: str, _redirect_uri: str) -> google_identity._TokenReply:
        return google_identity._TokenReply(
            id_token=_id_token(private_key), refresh_token="r1", scope="openid email gmail"
        )

    monkeypatch.setattr(google_identity, "_exchange_code", exchange)

    grant = await google_identity.google_grant_from_code(
        "code", redirect_uri=_REDIRECT, nonce=_NONCE
    )

    assert (grant.refresh_token, grant.scopes) == ("r1", frozenset({"openid", "email", "gmail"}))


async def test_a_grant_without_a_refresh_token_is_refused(
    monkeypatch: pytest.MonkeyPatch, private_key: rsa.RSAPrivateKey
) -> None:
    async def exchange(_code: str, _redirect_uri: str) -> google_identity._TokenReply:
        return google_identity._TokenReply(id_token=_id_token(private_key))

    monkeypatch.setattr(google_identity, "_exchange_code", exchange)

    with pytest.raises(google_identity.GoogleSignInError):
        await google_identity.google_grant_from_code("code", redirect_uri=_REDIRECT, nonce=_NONCE)


def test_the_connect_url_asks_for_offline_access_and_fresh_consent() -> None:
    url = urlsplit(
        google_identity.google_connect_url(
            state="s", nonce="n", redirect_uri=_REDIRECT, scopes=("gmail", "calendar")
        )
    )
    query = {key: values[0] for key, values in parse_qs(url.query).items()}

    assert (query["access_type"], query["prompt"]) == ("offline", "consent")
    assert query["scope"] == "openid email gmail calendar"


def _with_extra_emails(monkeypatch: pytest.MonkeyPatch, emails: str) -> None:
    settings = GoogleSignInSettings(
        google_oauth_client_id=_CLIENT,
        google_oauth_client_secret=SecretStr("secret"),
        engine_sign_in_extra_emails=emails,
        app_env="development",
    )
    monkeypatch.setattr(google_identity, "get_google_sign_in_settings", lambda: settings)


async def test_a_listed_outside_address_is_admitted(
    monkeypatch: pytest.MonkeyPatch, private_key: rsa.RSAPrivateKey
) -> None:
    _with_extra_emails(monkeypatch, "Tester@Gmail.com other@lokam.ai")

    identity = await _sign_in(
        monkeypatch, _id_token(private_key, hd=None, email="tester@gmail.com")
    )

    assert identity.email == "tester@gmail.com"


@pytest.mark.parametrize("overrides", [{"email": "stranger@gmail.com"}, {"email_verified": False}])
async def test_an_unlisted_or_unverified_outside_address_is_still_refused(
    monkeypatch: pytest.MonkeyPatch, private_key: rsa.RSAPrivateKey, overrides: dict[str, object]
) -> None:
    _with_extra_emails(monkeypatch, "tester@gmail.com")

    with pytest.raises(GoogleSignInError):
        await _sign_in(
            monkeypatch,
            _id_token(private_key, hd=None, **{"email": "tester@gmail.com", **overrides}),
        )


def test_the_domain_hint_is_dropped_only_when_outside_addresses_are_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert "hd" in parse_qs(
        urlsplit(google_authorize_url(state="s", nonce="n", redirect_uri=_REDIRECT)).query
    )

    _with_extra_emails(monkeypatch, "tester@gmail.com")

    query = parse_qs(
        urlsplit(google_authorize_url(state="s", nonce="n", redirect_uri=_REDIRECT)).query
    )
    assert "hd" not in query


def test_the_allowlist_is_ignored_in_production() -> None:
    settings = GoogleSignInSettings(
        app_env="production", engine_sign_in_extra_emails="tester@gmail.com"
    )

    assert settings.extra_sign_in_emails == frozenset()
