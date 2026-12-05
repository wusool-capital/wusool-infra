"""Thin routes: parse, authenticate, call the use case, return the view."""

from typing import Annotated

from fastapi import APIRouter, Cookie, Header, Response

from app.modules.auth import SESSION_COOKIE
from app.modules.identity.api.dependencies import (
    CurrentAccess,
    CurrentUser,
    Service,
    WriteUnitDep,
    require,
)
from app.modules.identity.api.schemas import LogoutView, MeView, ProfilePatch
from app.modules.identity.api.sign_in import SIGNED_OUT
from app.modules.identity.api.sign_in import router as sign_in_router
from app.modules.identity.domain.permissions import Permission
from app.modules.identity.domain.profile import Access, CoreProfile
from app.modules.utilities.api.problems import ProblemDetail, problem

_PROBLEMS: dict[int | str, dict[str, type[ProblemDetail]]] = {
    status: {"model": ProblemDetail}
    for status in (400, 401, 403, 404, 409, 412, 422, 428, 502, 503)
}

LOGOUT_PATH = "/cdn-cgi/access/logout"

router = APIRouter(prefix="/api/v1", tags=["identity"], responses=_PROBLEMS)
router.include_router(sign_in_router)

IfMatch = Annotated[str | None, Header()]


def _require_if_match(if_match: str | None) -> str:
    if not if_match:
        raise problem(
            428,
            "if_match_required",
            "Precondition required",
            "Reload the page and try again: this edit has no version to check against.",
        )
    return if_match


def _etag(response: Response, profile: CoreProfile) -> None:
    response.headers["ETag"] = f'"{profile.etag}"'


def _me(user_id: str, name: str, email: str, access: Access) -> MeView:
    profile = access.profile
    return MeView(
        id=user_id,
        name=name,
        email=email,
        full_name=profile.full_name if profile else None,
        title=profile.title if profile else None,
        whatsapp=profile.whatsapp if profile else None,
        time_zone=profile.time_zone if profile else None,
        slack_user_id=profile.slack_user_id if profile else None,
        roles=list(profile.roles) if profile else [],
        permissions=sorted(access.permissions),
    )


@router.get(
    "/me",
    operation_id="getCurrentUser",
    response_model=MeView,
    dependencies=[require(Permission.PROFILE_VIEW_OWN)],
)
async def get_me(user: CurrentUser, access: CurrentAccess, response: Response) -> MeView:
    if access.profile is not None:
        _etag(response, access.profile)
    return _me(user.id, user.name, user.email, access)


@router.patch(
    "/me",
    operation_id="updateProfile",
    response_model=MeView,
    dependencies=[require(Permission.PROFILE_EDIT_OWN)],
)
async def update_me(
    body: ProfilePatch,
    user: CurrentUser,
    access: CurrentAccess,
    service: Service,
    unit: WriteUnitDep,
    response: Response,
    if_match: IfMatch = None,
) -> MeView:
    profile = await service.update_profile(unit, body.to_domain(), _require_if_match(if_match))
    _etag(response, profile)
    return _me(
        user.id, user.name, user.email, Access(profile=profile, permissions=access.permissions)
    )


@router.post(
    "/auth/logout",
    operation_id="logOut",
    response_model=LogoutView,
    dependencies=[require(Permission.PROFILE_VIEW_OWN)],
)
async def log_out(
    unit: WriteUnitDep,
    response: Response,
    engine_session: Annotated[
        str | None, Cookie(alias=SESSION_COOKIE, include_in_schema=False)
    ] = None,
) -> LogoutView:
    await unit.record("user.logged_out", "Signed out")
    if engine_session is None:
        return LogoutView(logout_url=LOGOUT_PATH)
    # A Google session has no Access logout page to visit; the cookie is the sign-in.
    response.delete_cookie(SESSION_COOKIE, path="/")
    return LogoutView(logout_url=f"{SIGNED_OUT}?reason=signed_out")
