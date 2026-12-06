"""The one rule for turning a configured database URL into one the async engine accepts."""

_SYNC_PREFIXES = ("postgresql://", "postgres://", "postgresql+psycopg2://", "postgresql+psycopg://")


def asyncpg_url(url: str) -> str:
    """Deploy and CI pass a sync Postgres URL; the async engine needs asyncpg."""
    for prefix in _SYNC_PREFIXES:
        if url.startswith(prefix):
            return "postgresql+asyncpg://" + url[len(prefix) :]
    return url
