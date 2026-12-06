"""Composition root: the connection service, and the mailbox list the ingest loop reads."""

from functools import lru_cache

import httpx

from app.modules.auth import get_google_sign_in_settings
from app.modules.connections.application.mailboxes import ConnectedMailboxes, DelegatedConnections
from app.modules.connections.application.service import ConnectionService
from app.modules.connections.config import get_settings
from app.modules.connections.persistence.connection_store import PostgresConnectionStore
from app.modules.connections.persistence.database import get_sessionmaker
from app.modules.connections.providers.google_oauth import GoogleOAuth
from app.modules.connections.providers.identity_users import IdentityUsers
from app.modules.connections.providers.secrets_vault import SecretsManagerVault
from app.modules.google_workspace import (
    CALENDAR_EVENTS,
    CALENDAR_READONLY,
    GMAIL_READONLY,
    UserTokenSource,
)
from app.modules.identity import identity_service

# Reading is required; calendar write is asked for but optional, so read-only grants keep working.
GOOGLE_REQUIRED_SCOPES = frozenset({GMAIL_READONLY, CALENDAR_READONLY})
GOOGLE_REQUESTED_SCOPES = (GMAIL_READONLY, CALENDAR_READONLY, CALENDAR_EVENTS)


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
        GOOGLE_REQUIRED_SCOPES,
    )


@lru_cache
def connected_mailboxes() -> ConnectedMailboxes:
    return ConnectedMailboxes(PostgresConnectionStore(get_sessionmaker()), _vault())


@lru_cache
def delegated_connections() -> DelegatedConnections:
    return DelegatedConnections(
        PostgresConnectionStore(get_sessionmaker()), IdentityUsers(identity_service())
    )


def user_token_source(http: httpx.AsyncClient) -> UserTokenSource | None:
    """Access tokens from people's own grants, or None when the OAuth client isn't configured."""
    google = get_google_sign_in_settings()
    if not google.google_oauth_client_id or google.google_oauth_client_secret is None:
        return None
    return UserTokenSource(
        google.google_oauth_client_id,
        google.google_oauth_client_secret.get_secret_value(),
        connected_mailboxes(),
        http,
    )
