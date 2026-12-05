"""Settings for connecting people's Google accounts. Off unless switched on."""

from functools import lru_cache

from pydantic_settings import SettingsConfigDict

from app.modules.utilities import SecretsManagerSettings


class ConnectionsSettings(SecretsManagerSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str

    # Off until the engine schema, IAM and OAuth redirect URI exist in the environment.
    google_connect_enabled: bool = False
    # Where refresh tokens go, e.g. `/wusool/dev/google-tokens`. Empty keeps connecting off.
    google_token_secret_prefix: str = ""
    google_token_aws_region: str = "eu-central-1"


@lru_cache
def get_settings() -> ConnectionsSettings:
    return ConnectionsSettings()
