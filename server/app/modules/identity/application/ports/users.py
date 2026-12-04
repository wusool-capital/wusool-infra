"""Port for finding the team member behind a sign-in."""

from typing import Protocol

from app.modules.identity.domain.user import SignedInUser


class UsersReaderPort(Protocol):
    async def member_by_email(self, email: str) -> SignedInUser | None:
        """The active team member with this email, matched case-insensitively."""
        ...
