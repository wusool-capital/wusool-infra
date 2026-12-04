"""In-memory stand-ins for identity's ports, shared by the unit tests."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from app.modules.events import EventDetail
from app.modules.identity.domain.idempotency import IdempotencyClaim, Replay
from app.modules.identity.domain.profile import CoreProfile, ProfileChanges
from app.modules.identity.domain.user import SignedInUser

CORE_ID = UUID("00000000-0000-0000-0000-000000000001")
JULES = SignedInUser(id="attio-jules", name="Jules", email="jules@wusoolcapital.com")
UPDATED_AT = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NEW_UPDATED_AT = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def profile() -> CoreProfile:
    return CoreProfile(
        core_user_id=CORE_ID,
        full_name="Jules Doe",
        title="Partner",
        whatsapp="+971501234567",
        time_zone="Asia/Dubai",
        slack_user_id="U1",
        roles=("admin",),
        updated_at=UPDATED_AT,
    )


@dataclass
class FakeProfiles:
    current: CoreProfile | None = field(default_factory=profile)
    permissions: frozenset[str] = frozenset({"profile.view_own", "profile.edit_own"})
    updates: list[ProfileChanges] = field(default_factory=list)

    async def find(self, user: SignedInUser) -> CoreProfile | None:
        return self.current

    async def permission_codes(self, core_user_id: UUID) -> frozenset[str]:
        return self.permissions

    async def find_core_user_id(self, user: SignedInUser) -> UUID | None:
        return self.current.core_user_id if self.current else None

    async def lock(self, core_user_id: UUID) -> CoreProfile | None:
        return self.current

    async def update(self, core_user_id: UUID, changes: ProfileChanges) -> datetime:
        self.updates.append(changes)
        return NEW_UPDATED_AT


@dataclass
class FakeUsers:
    members: dict[str, SignedInUser] = field(default_factory=lambda: {JULES.email: JULES})

    async def member_by_email(self, email: str) -> SignedInUser | None:
        return self.members.get(email)


@dataclass
class FakeIdempotency:
    """Mirrors `PostgresIdempotencyRepository`: a claim stays open until it has a status."""

    rows: dict[str, tuple[str, int | None, Replay | None]] = field(default_factory=dict)
    released: list[str] = field(default_factory=list)

    async def claim(self, key: str, scope: str) -> IdempotencyClaim:
        if key not in self.rows:
            self.rows[key] = (scope, None, None)
            return IdempotencyClaim(state="claimed")
        stored_scope, status, replay = self.rows[key]
        if status is None:
            return IdempotencyClaim(state="in_progress")
        if stored_scope != scope:
            return IdempotencyClaim(state="scope_mismatch")
        return IdempotencyClaim(state="replay", replay=replay)

    async def release(self, key: str) -> None:
        if key in self.rows and self.rows[key][1] is None:
            del self.rows[key]
            self.released.append(key)

    def complete(self, key: str, replay: Replay) -> None:
        scope, _, _ = self.rows[key]
        self.rows[key] = (scope, replay.response_status, replay)


@dataclass
class FakeUnit:
    """Stands in for `WriteContext`: records events instead of writing them."""

    profiles: FakeProfiles
    store: FakeIdempotency = field(default_factory=FakeIdempotency)
    user: SignedInUser = JULES
    events: list[tuple[str, str, EventDetail | None]] = field(default_factory=list)
    resources: list[dict[str, object]] = field(default_factory=list)

    @property
    def core_user_id(self) -> UUID | None:
        return self.profiles.current.core_user_id if self.profiles.current else None

    async def record(
        self, event_type: str, summary: str, detail: EventDetail | None = None
    ) -> None:
        self.events.append((event_type, summary, detail))

    async def record_resource(self, **kwargs: object) -> None:
        self.resources.append(kwargs)
        idempotency = kwargs["idempotency"]
        key = getattr(idempotency, "key", None)
        if key is not None:
            status = int(str(kwargs["response_status"]))
            self.store.complete(
                key,
                Replay(
                    resource=str(kwargs["resource"]),
                    resource_id=str(kwargs["resource_id"]),
                    response_status=status,
                ),
            )
