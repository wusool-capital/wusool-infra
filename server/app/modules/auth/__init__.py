"""Sign-in checks shared across modules: Sign in with Slack (the web app in
`matching_engine` and the Wusool MCP in `mcp`) and the Cloudflare Access token
check for the Engine."""

from app.modules.auth.providers.cloudflare_access import (
    AccessClaims,
    AccessKeysUnavailableError,
    AccessSignInError,
    access_configured,
    verify_access_jwt,
)
from app.modules.auth.providers.google_identity import (
    GoogleIdentity,
    GoogleSignInError,
    google_authorize_url,
    google_identity_from_code,
    google_sign_in_configured,
)
from app.modules.auth.providers.slack_identity import (
    SlackIdentity,
    SlackSignInError,
    authorize_url,
    identity_from_code,
    is_active_member,
    slack_sign_in_configured,
    workspace_team_id,
)
from app.modules.auth.session import (
    SESSION_COOKIE,
    cookie_secure,
    issue_session,
    public_base_url,
    read_session,
    session_configured,
    session_max_age,
)

__all__ = [
    "SESSION_COOKIE",
    "AccessClaims",
    "AccessKeysUnavailableError",
    "AccessSignInError",
    "GoogleIdentity",
    "GoogleSignInError",
    "SlackIdentity",
    "SlackSignInError",
    "access_configured",
    "authorize_url",
    "cookie_secure",
    "google_authorize_url",
    "google_identity_from_code",
    "google_sign_in_configured",
    "identity_from_code",
    "is_active_member",
    "issue_session",
    "public_base_url",
    "read_session",
    "session_configured",
    "session_max_age",
    "slack_sign_in_configured",
    "verify_access_jwt",
    "workspace_team_id",
]
