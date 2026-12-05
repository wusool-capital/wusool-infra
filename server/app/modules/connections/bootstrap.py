"""Composition root: the connection service, and the mailbox list the ingest loop reads."""

from functools import lru_cache

from app.modules.connections.application.mailboxes import ConnectedMailboxes
from app.modules.connections.application.service import ConnectionService
from app.modules.connections.config import get_settings
from app.modules.connections.persistence.connection_store import PostgresConnectionStore
from app.modules.connections.persistence.database import get_sessionmaker
from app.modules.connections.providers.google_oauth import GoogleOAuth
from app.modules.connections.providers.secrets_vault import SecretsManagerVault
from app.modules.google_workspace import CALENDAR_READONLY, GMAIL_READONLY


def connect_enabled() -> bool:
    settings = get_settings()
    return settings.google_connect_enabled and bool(settings.google_token_secret_prefix)


@lru_cache
def _vault() -> SecretsManagerVault:
    settings = get_settings()
    return SecretsManagerVault(
        settings.google_token_secret_prefix, settings.google_token_aws_region
    )


@lru_cache
def connection_service() -> ConnectionService:
    return ConnectionService(
        PostgresConnectionStore(get_sessionmaker()),
        _vault(),
        GoogleOAuth(),
        frozenset({GMAIL_READONLY, CALENDAR_READONLY}),
    )


@lru_cache
def connected_mailboxes() -> ConnectedMailboxes:
    return ConnectedMailboxes(PostgresConnectionStore(get_sessionmaker()), _vault())
