"""Settings for connecting people's Google accounts. Off unless switched on."""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import SettingsConfigDict

from app.modules.utilities import SecretsManagerSettings
from app.modules.utilities.domain.database_url import asyncpg_url


class ConnectionsSettings(SecretsManagerSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str

    # Off until the engine schema, IAM and OAuth redirect URI exist in the environment.
    google_connect_enabled: bool = False
    # Where refresh tokens go, e.g. `/wusool/dev/google-tokens`. Empty keeps connecting off.
    google_token_secret_prefix: str = ""
    google_token_aws_region: str = "eu-central-1"

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Deploy and CI pass a plain `postgresql://` URL; the async engine needs asyncpg."""
        return asyncpg_url(value)


@lru_cache
def get_settings() -> ConnectionsSettings:
    return ConnectionsSettings()
