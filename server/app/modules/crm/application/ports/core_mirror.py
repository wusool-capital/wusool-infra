"""Port for keeping the `core` schema current beside the public tables.

Writes run in the caller's transaction. A row the core schema cannot hold is
skipped and counted, never raised, so the public write still commits. Only an
infrastructure failure propagates.
"""

from decimal import Decimal
from typing import Protocol

from app.modules.crm.domain.core_records import (
    CoreBuyerRole,
    CoreMandate,
    CoreMeeting,
    CoreNote,
    CoreOrganization,
    CorePairDeal,
    CorePerson,
    CoreSellerRole,
    CoreUser,
    MirrorOutcome,
    MirrorTally,
)


class CoreMirrorPort(Protocol):
    @property
    def tally(self) -> MirrorTally: ...

    async def upsert_user(self, user: CoreUser) -> MirrorOutcome: ...

    async def upsert_organization(self, organization: CoreOrganization) -> MirrorOutcome:
        """Full-state write: a field left at its default is written as NULL."""
        ...

    async def ensure_organization(self, attio_record_id: str, name: str) -> MirrorOutcome:
        """Insert a name-only stub if missing; never changes an existing row."""
        ...

    async def remove_organization(self, attio_record_id: str) -> MirrorOutcome: ...

    async def upsert_person(self, person: CorePerson) -> MirrorOutcome: ...

    async def ensure_person(self, attio_record_id: str, full_name: str) -> MirrorOutcome:
        """Insert a name-only stub if missing; never changes an existing row."""
        ...

    async def remove_person(self, attio_record_id: str) -> MirrorOutcome: ...

    async def upsert_buyer_role(self, role: CoreBuyerRole) -> MirrorOutcome: ...

    async def remove_buyer_role(self, attio_entry_id: str) -> MirrorOutcome: ...

    async def upsert_seller_role(self, role: CoreSellerRole) -> MirrorOutcome: ...

    async def remove_seller_role(self, attio_entry_id: str) -> MirrorOutcome: ...

    async def upsert_mandate(self, mandate: CoreMandate) -> MirrorOutcome: ...

    async def remove_mandate(self, attio_record_id: str) -> MirrorOutcome:
        """Also removes the counterparty, if the deal is a buyer–seller pairing."""
        ...

    async def upsert_pair_deal(self, pair: CorePairDeal) -> MirrorOutcome:
        """The pairing as a counterparty on the buyer's mandate; retires its old mandate row."""
        ...

    async def upsert_note(self, note: CoreNote) -> MirrorOutcome: ...

    async def remove_note(self, attio_record_id: str) -> MirrorOutcome: ...

    async def upsert_meeting(self, meeting: CoreMeeting) -> MirrorOutcome: ...

    async def set_organization_score(
        self, attio_record_id: str, score: Decimal
    ) -> MirrorOutcome: ...

    async def set_person_score(self, attio_record_id: str, score: Decimal) -> MirrorOutcome: ...
