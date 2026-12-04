"""Settings for the identity API."""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import SettingsConfigDict

from app.modules.utilities import SecretsManagerSettings
from app.modules.utilities.domain.database_url import asyncpg_url


class IdentitySettings(SecretsManagerSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    # Off until roles are seeded: a missing permission is logged, not refused.
    enforce_permissions: bool = Field(
        default=False, validation_alias="IDENTITY_ENFORCE_PERMISSIONS"
    )

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Ensure the URL uses the asyncpg driver scheme regardless of input form."""
        return asyncpg_url(value)


@lru_cache
def get_settings() -> IdentitySettings:
    return IdentitySettings()
