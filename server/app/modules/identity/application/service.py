"""Identity use cases: sign-in today; profile, roles and log-out build on it."""

from app.modules.identity.application.ports.users import UsersReaderPort
from app.modules.identity.domain.user import SignedInUser


class IdentityService:
    def __init__(self, users: UsersReaderPort) -> None:
        self._users = users

    async def sign_in(self, email: str) -> SignedInUser | None:
        return await self._users.member_by_email(email)
