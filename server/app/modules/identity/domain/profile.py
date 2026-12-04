"""The signed-in person's core profile and what they may do, as plain values."""

from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, kw_only=True)
class CoreProfile:
    core_user_id: UUID
    full_name: str
    title: str | None
    whatsapp: str | None
    time_zone: str
    slack_user_id: str | None
    roles: tuple[str, ...]
    updated_at: datetime

    @property
    def etag(self) -> str:
        return self.updated_at.isoformat()


@dataclass(frozen=True, kw_only=True)
class ProfileChanges:
    """Only the fields in `sent` change; a null sent value clears the field."""

    sent: frozenset[str]
    full_name: str | None = None
    title: str | None = None
    whatsapp: str | None = None
    time_zone: str | None = None

    def applied_to(self, current: CoreProfile, updated_at: datetime) -> CoreProfile:
        return replace(
            current,
            full_name=self.full_name if "full_name" in self.sent else current.full_name,
            title=self.title if "title" in self.sent else current.title,
            whatsapp=self.whatsapp if "whatsapp" in self.sent else current.whatsapp,
            time_zone=self.time_zone if "time_zone" in self.sent else current.time_zone,
            updated_at=updated_at,
        )


@dataclass(frozen=True, kw_only=True)
class Access:
    """`profile` is None for a signed-in person with no core row; they hold no permissions."""

    profile: CoreProfile | None
    permissions: frozenset[str]
