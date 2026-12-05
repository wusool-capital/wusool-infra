"""Typed application configuration, loaded from environment variables / .env."""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import SettingsConfigDict

from app.modules.utilities import SecretsManagerSettings
from app.modules.utilities.domain.database_url import asyncpg_url


class Settings(SecretsManagerSettings):
    """Root application settings. Instantiate via `get_settings()`."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Read by nothing. The dev/prod split that actually matters is
    # `attio.config.ATTIO_IS_TEST`, which is deliberately independent of
    # environment naming — don't wire CRM behaviour to this.
    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str

    slack_bot_token: str
    slack_signing_secret: str

    # No ATTIO_API_KEY here: `app.modules.attio` owns the client and its
    # credential, and this module reaches Attio only through that module.
    # The webhook secret below is the exception — it belongs to this
    # module's own `/webhooks/attio` route, not to the client.
    # Signs inbound Attio webhook deliveries (`POST /webhooks/attio`) —
    # returned once by Attio in the response to `POST /v2/webhooks`, never
    # retrievable again after that. See `ddl_commands/shared/attio/signature.py`.
    attio_webhook_secret: str

    # Empty hides the template link in the wrong-template message.
    bulk_template_base_url: str = ""

    # Unexpected core-vs-public gaps tolerated by the nightly reconcile before it fails.
    core_gap_threshold: int = 0

    # The delegated mailboxes the interactions engine reads; the backfill gives each a connection.
    interactions_mailboxes: str = "jules@wusoolcapital.com ramzy@wusoolcapital.com"

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Ensure the URL uses the asyncpg driver scheme regardless of input form."""
        return asyncpg_url(value)


@lru_cache
def get_settings() -> Settings:
    """Return a cached, process-wide Settings instance."""
    return Settings()
