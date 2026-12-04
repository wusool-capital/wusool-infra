"""Who is signed in to the Engine and what they may do: sign-in through
Cloudflare Access, the profile routes (`/me`) and, as they land, roles,
permissions and the shared write dependency.

A peer module, not a full-access one: consumers import this root's `__all__`.
It depends only on `auth`, `events` and `utilities`, so every API module can
depend on it.
"""

from app.modules.identity.api.dependencies import CurrentUser, require_user
from app.modules.identity.api.router import router
from app.modules.identity.application.service import IdentityService
from app.modules.identity.bootstrap import identity_service
from app.modules.identity.domain.user import SignedInUser

__all__ = [
    "CurrentUser",
    "IdentityService",
    "SignedInUser",
    "identity_service",
    "require_user",
    "router",
]
