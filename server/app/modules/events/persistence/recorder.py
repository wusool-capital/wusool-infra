"""`SqlAlchemyEventRecorder`: the single writer of `audit.events` and `audit.raw_inputs`."""

import hashlib
from typing import Annotated
from uuid import UUID

from pydantic import Field, TypeAdapter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.domain.details import EventDetail
from app.modules.events.domain.event import EventInput, RawInput

_DETAIL = TypeAdapter(Annotated[EventDetail, Field(discriminator="kind")])

_INSERT_EVENT = text(
    """
    INSERT INTO audit.events (
        event_type, actor_kind, actor_user_id, mandate_id, counterparty_id,
        organization_id, person_id, source, source_url, summary,
        idempotency_key, correlation_id, detail, raw_input_id
    ) VALUES (
        :event_type, :actor_kind, :actor_user_id, :mandate_id, :counterparty_id,
        :organization_id, :person_id, :source, :source_url, :summary,
        :idempotency_key, :correlation_id, CAST(:detail AS jsonb), :raw_input_id
    )
    ON CONFLICT (idempotency_key) DO NOTHING
    RETURNING id
    """
)
_EXISTING_EVENT = text("SELECT id FROM audit.events WHERE idempotency_key = :key")
# set_config, not SET LOCAL: SET cannot take a bind parameter. `true` scopes it to the transaction.
_POINT_AT_EVENT = text("SELECT set_config('wusool.event_id', :event_id, true)")

_INSERT_RAW = text(
    """
    INSERT INTO audit.raw_inputs (source, external_id, content_type, body, sha256)
    VALUES (:source, :external_id, :content_type, :body, :sha256)
    ON CONFLICT (source, external_id) DO NOTHING
    RETURNING id
    """
)
_EXISTING_RAW = text(
    "SELECT id FROM audit.raw_inputs WHERE source = :source AND external_id = :external_id"
)


class SqlAlchemyEventRecorder:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, event: EventInput) -> UUID:
        links = event.links
        result = await self._session.execute(
            _INSERT_EVENT,
            {
                "event_type": event.event_type,
                "actor_kind": event.actor_kind,
                "actor_user_id": event.actor_user_id,
                "mandate_id": links.mandate_id,
                "counterparty_id": links.counterparty_id,
                "organization_id": links.organization_id,
                "person_id": links.person_id,
                "source": event.source,
                "source_url": event.source_url,
                "summary": event.summary,
                "idempotency_key": event.idempotency_key,
                "correlation_id": event.correlation_id,
                "detail": _DETAIL.dump_json(event.detail, warnings="error").decode(),
                "raw_input_id": event.raw_input_id,
            },
        )
        event_id = result.scalar_one_or_none()
        if event_id is None:
            existing = await self._session.execute(_EXISTING_EVENT, {"key": event.idempotency_key})
            event_id = existing.scalar_one()
        await self._session.execute(_POINT_AT_EVENT, {"event_id": str(event_id)})
        return event_id

    async def record_raw_input(self, raw: RawInput) -> UUID:
        params = {
            "source": raw.source,
            "external_id": raw.external_id,
            "content_type": raw.content_type,
            "body": raw.body,
            "sha256": hashlib.sha256(raw.body).hexdigest(),
        }
        result = await self._session.execute(_INSERT_RAW, params)
        raw_id = result.scalar_one_or_none()
        if raw_id is None:
            existing = await self._session.execute(
                _EXISTING_RAW, {"source": raw.source, "external_id": raw.external_id}
            )
            raw_id = existing.scalar_one()
        return raw_id
