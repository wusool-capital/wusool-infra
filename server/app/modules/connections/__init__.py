"""People's own Gmail and Calendar connections: the consent flow, the refresh tokens in
Secrets Manager, and the rows in `comms.user_connections`.

A peer module. `interactions` reads the connected mailboxes and their tokens through the
names below. Sign-in stays in `identity`; this module only attaches a connection to the
person who is already signed in.
"""

from app.modules.connections.api.desktop import router as desktop_router
from app.modules.connections.api.router import STATE_COOKIE, router
from app.modules.connections.application.mailboxes import ConnectedMailboxes, DelegatedConnections
from app.modules.connections.bootstrap import (
    connect_enabled,
    connected_mailboxes,
    delegated_connections,
    user_token_source,
)

__all__ = [
    "STATE_COOKIE",
    "ConnectedMailboxes",
    "DelegatedConnections",
    "connect_enabled",
    "connected_mailboxes",
    "delegated_connections",
    "desktop_router",
    "router",
    "user_token_source",
]
