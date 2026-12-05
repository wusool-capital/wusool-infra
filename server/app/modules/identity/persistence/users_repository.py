"""Team members from the `users` mirror of Attio's workspace members."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import User
from app.modules.identity.domain.emails import email_aliases
from app.modules.identity.domain.user import SignedInUser


class PostgresUsersRepository:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        email_domains: tuple[str, ...] = (),
    ) -> None:
        self._sessionmaker = sessionmaker
        self._email_domains = email_domains

    async def member_by_email(self, email: str) -> SignedInUser | None:
        aliases = email_aliases(email, self._email_domains)
        async with self._sessionmaker() as session:
            stmt = (
                select(User)
                .where(func.lower(User.email).in_(aliases), User.active.is_(True))
                # An exact address wins over its alias.
                .order_by((func.lower(User.email) == aliases[0]).desc())
            )
            user = (await session.execute(stmt.limit(1))).scalar_one_or_none()
        if user is None:
            return None
        return SignedInUser(id=user.attio_id, name=user.name, email=email.lower())
