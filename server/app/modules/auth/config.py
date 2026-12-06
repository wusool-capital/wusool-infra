"""Slack app credentials for Sign in with Slack. The same variables other modules
read; declared here so `auth` never depends on a consumer's settings."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import SettingsConfigDict

from app.modules.utilities import SecretsManagerSettings


class AuthSettings(SecretsManagerSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    slack_bot_token: str
    slack_client_id: str | None = None
    slack_client_secret: SecretStr | None = None


@lru_cache
def get_settings() -> AuthSettings:
    return AuthSettings()


class GoogleSignInSettings(SecretsManagerSettings):
    """Sign in with Google for the Engine. Unset leaves Google sign-in off."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    # Only accounts in this Workspace domain are admitted.
    google_hosted_domain: str = "wusoolcapital.com"
    # Defaults to production so a missing APP_ENV can never switch on the dev allowlist.
    app_env: str = "production"
    # Outside addresses admitted to Engine and Scribe sign-in, for dev testers only.
    engine_sign_in_extra_emails: str = ""
    # Signs the Engine session cookie. Unset leaves Google sign-in off.
    engine_session_secret: SecretStr | None = None
    engine_session_hours: int = Field(default=8, ge=1)
    # The Engine's own address: Google sends people back here, through the Worker.
    engine_public_url: str | None = None
    # Sessions renew while Scribe is used, so people sign in again only after this many idle days.
    scribe_session_days: int = Field(default=7, ge=1)
    # This server's HTTPS address: Google sends Scribe sign-ins back here.
    scribe_public_url: str | None = None

    @property
    def extra_sign_in_emails(self) -> frozenset[str]:
        # Ignored in production so a copied dev secret cannot open the live Engine.
        if self.app_env == "production":
            return frozenset()
        return frozenset(self.engine_sign_in_extra_emails.lower().split())

    @field_validator("engine_session_secret")
    @classmethod
    def long_enough_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < 32:
            raise ValueError("engine_session_secret must be at least 32 characters")
        return value


@lru_cache
def get_google_sign_in_settings() -> GoogleSignInSettings:
    return GoogleSignInSettings()
