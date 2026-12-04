"""Typed `audit.events.detail` shapes, one per event family.

Each carries a `kind` discriminator so persistence can serialize the union
without a loose `dict` crossing the boundary. Names and ids only, never PII values.
"""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, kw_only=True)
class NoDetail:
    """Event fully described by its type, links and summary."""

    kind: Literal["none"] = "none"


@dataclass(frozen=True, kw_only=True)
class RecordsDetail:
    """The records one write touched, by table and Attio id."""

    kind: Literal["records"] = "records"
    tables: tuple[str, ...] = ()
    attio_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ChangedFieldsDetail:
    """Field names changed by a write whose target has no capture trigger."""

    kind: Literal["changed_fields"] = "changed_fields"
    changed_fields: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ResourceDetail:
    """The resource an idempotent request created, so a repeat returns it."""

    kind: Literal["resource"] = "resource"
    resource: str
    resource_id: str
    response_status: int


EventDetail = NoDetail | RecordsDetail | ChangedFieldsDetail | ResourceDetail
