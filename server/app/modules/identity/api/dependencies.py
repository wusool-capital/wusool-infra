"""Who is calling and what they may do: sign-in, permissions, the write transaction,
and `Idempotency-Key` replays. Routes compose these; none of them write business data."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Cookie, Depends, Header, HTTPException, params
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.auth import (
    SESSION_COOKIE,
    get_google_sign_in_settings,
    read_scribe_session,
    read_session,
    session_configured,
)
from app.modules.events import (
    EventDetail,
    EventInput,
    NoDetail,
    ResourceDetail,
    SqlAlchemyEventRecorder,
)
from app.modules.identity.application.ports.idempotency import IdempotencyPort
from app.modules.identity.application.ports.profiles import ProfileWriterPort
from app.modules.identity.application.service import IdentityService
from app.modules.identity.bootstrap import (
    complete_idempotency_claim,
    idempotency_store,
    identity_service,
    identity_sessionmaker,
    profile_writer,
)
from app.modules.identity.config import get_settings
from app.modules.identity.domain.idempotency import Replay
from app.modules.identity.domain.permissions import Permission
from app.modules.identity.domain.profile import Access
from app.modules.identity.domain.user import SignedInUser
from app.modules.utilities.api.problems import problem

logger = logging.getLogger(__name__)

Service = Annotated[IdentityService, Depends(identity_service)]


async def require_user(
    service: Service,
    engine_session: Annotated[
        str | None, Cookie(alias=SESSION_COOKIE, include_in_schema=False)
    ] = None,
) -> SignedInUser:
    if not session_configured():
        raise problem(
            503, "api_disabled", "Unavailable", "The Engine API is not configured on this server."
        )
    email = read_session(engine_session) if engine_session else None
    if not email:
        raise problem(401, "unauthenticated", "Sign in required", "Sign in to continue.")
    # Checked on every request, so a suspended person is locked out at once.
    user = await service.sign_in(email)
    if user is None:
        raise problem(
            403,
            "unknown_user",
            "Not allowed",
            "This email is not a Wusool team member. Ask an admin to add it in Attio.",
        )
    return user


CurrentUser = Annotated[SignedInUser, Depends(require_user)]

SCRIBE_SESSION_HEADER = "X-Scribe-Session"


def sign_in_required() -> HTTPException:
    return HTTPException(status_code=401, detail={"code": "sign_in_required"})


async def optional_scribe_user(
    service: Service,
    session: Annotated[str | None, Header(alias=SCRIBE_SESSION_HEADER)] = None,
) -> SignedInUser | None:
    """None when Scribe sent no session; a bad or revoked one is refused, so Scribe signs out."""
    if session is None:
        return None
    parsed = read_scribe_session(session)
    if parsed is None:
        raise sign_in_required()
    # Checked on every request, so a deactivated member loses Scribe access at once.
    user = await service.desktop_sign_in(
        parsed.email, get_google_sign_in_settings().extra_sign_in_emails
    )
    if user is None:
        raise sign_in_required()
    return user


OptionalScribeUser = Annotated[SignedInUser | None, Depends(optional_scribe_user)]


async def require_scribe_user(user: OptionalScribeUser) -> SignedInUser:
    if user is None:
        raise sign_in_required()
    return user


ScribeUser = Annotated[SignedInUser, Depends(require_scribe_user)]


async def current_access(user: CurrentUser, service: Service) -> Access:
    return await service.access_for(user)


CurrentAccess = Annotated[Access, Depends(current_access)]


def permissions_enforced() -> bool:
    return get_settings().enforce_permissions


PermissionsEnforced = Annotated[bool, Depends(permissions_enforced)]


def require(permission: Permission) -> params.Depends:
    """Refuse with 403 when enforcing; otherwise log the miss and let the request through."""

    async def check(access: CurrentAccess, enforced: PermissionsEnforced) -> None:
        if permission in access.permissions:
            return
        logger.warning(
            "Permission missing", extra={"permission": permission.value, "enforced": enforced}
        )
        if enforced:
            raise problem(
                403,
                "forbidden",
                "Forbidden",
                f"Your role does not include {permission.value}. Ask an admin.",
            )

    return Depends(check)


@dataclass(frozen=True, kw_only=True)
class WriteContext:
    """One write's transaction: the signed-in person, their core id, and the event log."""

    user: SignedInUser
    core_user_id: UUID | None
    session: AsyncSession
    correlation_id: UUID
    profiles: ProfileWriterPort

    async def record(
        self, event_type: str, summary: str, detail: EventDetail | None = None
    ) -> None:
        await SqlAlchemyEventRecorder(self.session).record(
            self._event(event_type, summary, detail or NoDetail(), key=None)
        )

    async def record_resource(
        self,
        *,
        event_type: str,
        summary: str,
        resource: str,
        resource_id: str,
        response_status: int,
        idempotency: "Idempotent",
    ) -> None:
        """Record the created resource, and complete the idempotency claim in the same write."""
        detail = ResourceDetail(
            resource=resource, resource_id=resource_id, response_status=response_status
        )
        await SqlAlchemyEventRecorder(self.session).record(
            self._event(event_type, summary, detail, key=idempotency.key)
        )
        if idempotency.key is not None:
            await complete_idempotency_claim(self.session, idempotency.key, response_status)

    def _event(
        self, event_type: str, summary: str, detail: EventDetail, *, key: str | None
    ) -> EventInput:
        if self.core_user_id is None:
            # No core row to attribute to; the Attio member id keeps the trail, never an email.
            return EventInput(
                event_type=event_type,
                actor_kind="system",
                source="engine",
                summary=f"{summary} (Attio member {self.user.id})",
                correlation_id=self.correlation_id,
                idempotency_key=key,
                detail=detail,
            )
        return EventInput(
            event_type=event_type,
            actor_kind="user",
            actor_user_id=self.core_user_id,
            source="engine",
            summary=summary,
            correlation_id=self.correlation_id,
            idempotency_key=key,
            detail=detail,
        )


async def write_context(
    user: CurrentUser,
    sessionmaker: Annotated[async_sessionmaker[AsyncSession], Depends(identity_sessionmaker)],
) -> AsyncIterator[WriteContext]:
    """Opens the write's transaction; commits when the route returns, rolls back on an error."""
    async with sessionmaker() as session, session.begin():
        profiles = profile_writer(session)
        yield WriteContext(
            user=user,
            core_user_id=await profiles.find_core_user_id(user),
            session=session,
            correlation_id=uuid4(),
            profiles=profiles,
        )


WriteUnitDep = Annotated[WriteContext, Depends(write_context)]


@dataclass(frozen=True, kw_only=True)
class Idempotent:
    """`key` is namespaced by the Attio member id. `replay` is set on a repeat."""

    key: str | None
    replay: Replay | None


IdempotencyHeader = Annotated[str | None, Header(alias="Idempotency-Key", max_length=255)]
Store = Annotated[IdempotencyPort, Depends(idempotency_store)]


def idempotency_key(scope: str) -> params.Depends:
    async def claim(
        user: CurrentUser, store: Store, raw_key: IdempotencyHeader = None
    ) -> AsyncIterator[Idempotent]:
        if raw_key is None:
            yield Idempotent(key=None, replay=None)
            return
        key = f"{user.id}:{raw_key}"
        result = await store.claim(key, scope)
        if result.state == "in_progress":
            raise problem(
                409,
                "request_in_progress",
                "Request in progress",
                "The first request with this Idempotency-Key has not finished. Retry shortly.",
            )
        if result.state == "scope_mismatch":
            raise problem(
                422,
                "idempotency_key_reused",
                "Idempotency key reused",
                "This Idempotency-Key was used for a different request.",
            )
        try:
            yield Idempotent(key=key, replay=result.replay)
        finally:
            # A request that never completed frees its key, so the client can retry.
            if result.state == "claimed":
                await store.release(key)

    return Depends(claim)
