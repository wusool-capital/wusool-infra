"""Typed application configuration, loaded from environment variables / .env."""

from datetime import date
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import SettingsConfigDict

from app.modules.utilities import SecretsManagerSettings
from app.modules.utilities.domain.database_url import asyncpg_url


class Settings(SecretsManagerSettings):
    """Root application settings. Instantiate via `get_settings()`."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str

    # The shared key older Scribe versions send. min_length stops "" from authenticating.
    desktop_api_key: str | None = Field(default=None, min_length=1)
    # Last day the shared key is accepted; unset means only Scribe sessions work.
    desktop_api_key_accepted_until: date | None = None

    # Email delivery for POST /desktop/feedback only, via SES. Both optional
    # on purpose: this module's real job (ingest/summarize) must not fail
    # to boot over credentials one auxiliary endpoint needs. The feedback
    # row is durable regardless -- with either unset, the route just skips
    # scheduling the background email (see api/feedback.py) and still
    # returns 200. feedback_email_from must be an SES-verified identity in
    # this account/region, or SES rejects the send. feedback_email_to is
    # space-separated (same convention as LEAD_MAGNET_FRAME_ANCESTORS) --
    # one or more recipients.
    feedback_email_to: str = ""
    feedback_email_from: str = ""

    # AWS Bedrock. Access key/secret are optional: the standard AWS
    # credential provider chain (IAM role, ECS/EC2 task role, local profile,
    # env) applies when unset.
    aws_region: str = "eu-central-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_bedrock_model_id: str = "eu.anthropic.claude-sonnet-4-6"

    # Proofread: its own model and output budget. Output is only the changed
    # lines (numbered, without the original text), so it needs far less.
    correction_model_id: str = "eu.anthropic.claude-sonnet-4-6"
    correction_max_tokens: int = 4096

    summary_max_tokens: int = 8192
    summary_max_tokens_per_chunk: int = 8000
    max_concurrent_summaries: int = 1
    max_transcript_chars: int = 1_500_000

    @field_validator("desktop_api_key", "desktop_api_key_accepted_until", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: str | date | None) -> str | date | None:
        # A copied .env.example leaves these blank; blank means "no key accepted".
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Ensure the URL uses the asyncpg driver scheme regardless of input form."""
        return asyncpg_url(value)


@lru_cache
def get_settings() -> Settings:
    """Return a cached, process-wide Settings instance."""
    return Settings()
