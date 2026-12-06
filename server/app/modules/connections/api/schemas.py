"""Connection view models: camelCase on the wire, frozen."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from app.modules.connections.domain.connection import ConnectionStatus


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, frozen=True)


class GoogleConnectionView(ApiModel):
    """Whether this person's Gmail and Calendar are connected. `enabled` is false until set up."""

    enabled: bool
    connected: bool
    status: ConnectionStatus | None = None
    email: str | None = None
    issue: str | None = None
    connected_at: datetime | None = None


class DesktopGoogleConnection(BaseModel):
    """Scribe's view of the person's Google connection; snake_case like every `/desktop` reply."""

    model_config = ConfigDict(frozen=True)

    enabled: bool
    connected: bool
    status: ConnectionStatus | None = None
    email: str | None = None
    issue: str | None = None


class DesktopConnectStart(BaseModel):
    model_config = ConfigDict(frozen=True)

    url: str
