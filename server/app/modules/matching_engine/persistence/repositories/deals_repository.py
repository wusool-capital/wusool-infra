"""Writes the `deals` row an approval creates. Like the other repositories,
it only flushes — the unit of work owns commit/rollback."""

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.deal import Deal
from app.modules.activities import (
    ActivityActor,
    ActivitySource,
    SqlAlchemyDealStageRecorder,
)
from app.modules.crm import CoreMandate, MirrorEvent, core_mirror
from app.modules.matching_engine.domain.matching.deals import DealRecord


class DealRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._stages = SqlAlchemyDealStageRecorder(session)

    async def upsert(self, deal: DealRecord, *, actor: ActivityActor) -> None:
        # Locked read so the change records once, whichever of this or the webhook commits first.
        previous_stage = await self._stages.current_stage(deal.attio_id)
        # ON CONFLICT: the inbound Attio webhook may have synced this deal
        # before the approval commits.
        stmt = insert(Deal).values(
            attio_id=deal.attio_id,
            name=deal.name,
            stage=deal.stage,
            buyer_organization_attio_id=deal.buyer_attio_id,
            seller_organization_attio_id=deal.seller_attio_id,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[Deal.attio_id],
            # An unstaged deal must not blank a stage the sync already stored.
            set_={
                "stage": func.coalesce(stmt.excluded.stage, Deal.stage),
                "updated_at": func.now(),
                "removed_at": None,
            },
        )
        await self._session.execute(stmt)
        # An approval has no owner to hand over, so the core mandate is skipped
        # until the next Attio sync fills it in.
        await core_mirror(
            self._session, MirrorEvent(actor_kind="system", source="engine")
        ).upsert_mandate(
            CoreMandate(
                attio_record_id=deal.attio_id,
                name=deal.name,
                side="sell",
                client_attio_id=deal.seller_attio_id,
                stage_title=deal.stage,
            )
        )
        await self._stages.record_change(
            deal_attio_id=deal.attio_id,
            previous_stage=previous_stage,
            new_stage=deal.stage,
            actor=actor,
            source=ActivitySource.MATCHING_ENGINE,
        )
        await self._session.flush()
