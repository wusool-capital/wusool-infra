"""Search results for the Engine's organization and person look-ups."""

from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class OrganizationHit:
    id: str
    name: str
    hq: str | None
    website: str | None


@dataclass(frozen=True, kw_only=True)
class PersonHit:
    id: str
    name: str
    org: str
    title: str | None
    email: str | None


@dataclass(frozen=True, kw_only=True)
class OrganizationsPage:
    rows: tuple[OrganizationHit, ...]
    next_cursor: str | None


@dataclass(frozen=True, kw_only=True)
class PeoplePage:
    rows: tuple[PersonHit, ...]
    next_cursor: str | None
