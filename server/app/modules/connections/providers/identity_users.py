"""Finds a person's `core.users` id through the identity module."""

from uuid import UUID

from app.modules.identity import IdentityService


class IdentityUsers:
    def __init__(self, identity: IdentityService) -> None:
        self._identity = identity

    async def core_user_id(self, email: str) -> UUID | None:
        user = await self._identity.sign_in(email)
        if user is None:
            return None
        access = await self._identity.access_for(user)
        return access.profile.core_user_id if access.profile else None
