"""Who is signed in to the Engine and what they may do: sign-in through Google
(session cookie), the profile routes (`/me`), permissions, and the shared write dependency.

A peer module, not a full-access one: consumers import this root's `__all__`.
It depends only on `auth`, `events` and `utilities`, so every API module can
depend on it.
"""

from app.modules.identity.api.dependencies import (
    CurrentUser,
    Idempotent,
    OptionalScribeUser,
    ScribeUser,
    WriteContext,
    idempotency_key,
    optional_scribe_user,
    require,
    require_scribe_user,
    require_user,
    sign_in_required,
    write_context,
)
from app.modules.identity.api.desktop_sign_in import router as desktop_router
from app.modules.identity.api.problems import install_identity_problem_handlers
from app.modules.identity.api.router import router
from app.modules.identity.application.service import IdentityService
from app.modules.identity.bootstrap import identity_service
from app.modules.identity.domain.permissions import Permission
from app.modules.identity.domain.user import SignedInUser

__all__ = [
    "CurrentUser",
    "Idempotent",
    "IdentityService",
    "OptionalScribeUser",
    "Permission",
    "ScribeUser",
    "SignedInUser",
    "WriteContext",
    "desktop_router",
    "identity_service",
    "idempotency_key",
    "install_identity_problem_handlers",
    "optional_scribe_user",
    "require",
    "require_scribe_user",
    "require_user",
    "router",
    "sign_in_required",
    "write_context",
]
