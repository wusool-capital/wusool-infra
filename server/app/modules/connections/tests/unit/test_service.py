import pytest

from app.modules.connections.application.service import ConnectionService
from app.modules.connections.domain.connection import Grant, RefusalReason
from app.modules.connections.domain.errors import ConnectRefused
from app.modules.connections.tests.unit.fakes import (
    CORE_ID,
    SCOPES,
    FakeOAuth,
    FakeStore,
    FakeVault,
)


async def _same(_email: str) -> bool:
    return True


async def _other(_email: str) -> bool:
    return False


def _parts(
    oauth: FakeOAuth | None = None,
) -> tuple[ConnectionService, FakeStore, FakeVault, FakeOAuth]:
    store, vault, google = FakeStore(), FakeVault(), oauth or FakeOAuth()
    return ConnectionService(store, vault, google, SCOPES), store, vault, google


async def _connect(service: ConnectionService, same=_same):  # type: ignore[no-untyped-def]
    return await service.connect(
        CORE_ID, code="c", redirect_uri="r", nonce="n", is_same_person=same
    )


async def test_connecting_stores_the_token_in_the_vault_and_a_row() -> None:
    service, store, vault, _ = _parts()

    connection = await _connect(service)

    assert connection.mailbox == "jules@wusoolcapital.com"
    assert list(vault.secrets.values()) == ["refresh-1"]
    assert store.rows[CORE_ID].secret_arn == connection.secret_arn


async def test_a_refused_exchange_connects_nothing() -> None:
    service, store, vault, _ = _parts(FakeOAuth(refuse=True))

    with pytest.raises(ConnectRefused) as raised:
        await _connect(service)

    assert raised.value.reason is RefusalReason.FAILED
    assert (store.rows, vault.secrets) == ({}, {})


async def test_missing_a_required_scope_connects_nothing() -> None:
    service, store, vault, _ = _parts(
        FakeOAuth(Grant("jules@wusoolcapital.com", "r", frozenset({"gmail"})))
    )

    with pytest.raises(ConnectRefused) as raised:
        await _connect(service)

    assert raised.value.reason is RefusalReason.SCOPES_MISSING
    assert (store.rows, vault.secrets) == ({}, {})


async def test_another_persons_account_connects_nothing() -> None:
    service, store, vault, _ = _parts()

    with pytest.raises(ConnectRefused) as raised:
        await _connect(service, _other)

    assert raised.value.reason is RefusalReason.WRONG_ACCOUNT
    assert (store.rows, vault.secrets) == ({}, {})


async def test_disconnecting_revokes_at_google_and_removes_the_token_and_row() -> None:
    service, store, vault, google = _parts()
    await _connect(service)

    assert await service.disconnect(CORE_ID) is True

    assert (google.revoked, vault.secrets, store.rows) == (["refresh-1"], {}, {})


async def test_disconnecting_without_a_connection_does_nothing() -> None:
    service, _, _, google = _parts()

    assert await service.disconnect(CORE_ID) is False
    assert google.revoked == []
