"""Identity use cases: sign-in, the caller's access, and profile changes."""

from app.modules.events import ChangedFieldsDetail
from app.modules.identity.application.ports.profiles import ProfilesReaderPort
from app.modules.identity.application.ports.users import UsersReaderPort
from app.modules.identity.application.ports.write import WriteUnit
from app.modules.identity.domain.errors import ProfileUnavailableError, StaleProfileError
from app.modules.identity.domain.profile import Access, CoreProfile, ProfileChanges
from app.modules.identity.domain.user import SignedInUser


def _same_version(etag: str, if_match: str) -> bool:
    # Entity tags travel quoted, and a proxy may mark them weak.
    return etag == if_match.removeprefix("W/").strip('"')


class IdentityService:
    def __init__(self, users: UsersReaderPort, profiles: ProfilesReaderPort) -> None:
        self._users = users
        self._profiles = profiles

    async def sign_in(self, email: str) -> SignedInUser | None:
        return await self._users.member_by_email(email)

    async def desktop_sign_in(
        self, email: str, dev_allowlist: frozenset[str]
    ) -> SignedInUser | None:
        """A member, or in development an allowlisted address with no member row."""
        member = await self.sign_in(email)
        if member is not None:
            return member
        address = email.lower()
        if address not in dev_allowlist:
            return None
        return SignedInUser(id=f"dev:{address}", name=address.split("@")[0], email=address)

    async def access_for(self, user: SignedInUser) -> Access:
        profile = await self._profiles.find(user)
        if profile is None:
            return Access(profile=None, permissions=frozenset())
        return Access(
            profile=profile,
            permissions=await self._profiles.permission_codes(profile.core_user_id),
        )

    async def update_profile(
        self, unit: WriteUnit, changes: ProfileChanges, if_match: str
    ) -> CoreProfile:
        core_user_id = unit.core_user_id
        if core_user_id is None:
            raise ProfileUnavailableError()
        current = await unit.profiles.lock(core_user_id)
        if current is None:
            raise ProfileUnavailableError()
        if not _same_version(current.etag, if_match):
            raise StaleProfileError()
        fields = tuple(sorted(changes.sent))
        await unit.record(
            "user.profile_updated",
            "Profile updated",
            ChangedFieldsDetail(changed_fields=fields),
        )
        updated_at = await unit.profiles.update(core_user_id, changes)
        return changes.applied_to(current, updated_at=updated_at)
