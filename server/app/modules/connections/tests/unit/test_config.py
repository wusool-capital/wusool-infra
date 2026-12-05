from app.modules.connections.config import ConnectionsSettings


def test_a_plain_postgres_url_becomes_an_async_one() -> None:
    settings = ConnectionsSettings(database_url="postgresql://u:p@db:5432/wusool")

    assert settings.database_url == "postgresql+asyncpg://u:p@db:5432/wusool"
