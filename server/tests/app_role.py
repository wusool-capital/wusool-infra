"""Run a test transaction with the app's own database rights, not the superuser's.

Prod connects as `wusool_app`. Engine-schema rights come only from the migrations,
so a write the migrations never granted fails here as it would in prod. The
public-schema grants stand in for `utilities/db_roles.py`, which CI never runs.
Every statement is transactional and rolls back with the test.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

_ACT_AS_APP_ROLE = (
    "GRANT USAGE ON SCHEMA public TO wusool_app",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO wusool_app",
    "GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO wusool_app",
    "SET LOCAL ROLE wusool_app",
)


async def act_as_app_role(conn: AsyncConnection) -> None:
    """Switch the open transaction on `conn` to `wusool_app`."""
    for statement in _ACT_AS_APP_ROLE:
        await conn.execute(text(statement))
