"""Thin routes: parse, authenticate, call the use case, return the view."""

from fastapi import APIRouter

from app.modules.identity.api.dependencies import CurrentUser
from app.modules.identity.api.schemas import MeView
from app.modules.utilities.api.problems import ProblemDetail

_PROBLEMS: dict[int | str, dict[str, type[ProblemDetail]]] = {
    status: {"model": ProblemDetail}
    for status in (400, 401, 403, 404, 409, 412, 422, 428, 502, 503)
}

router = APIRouter(prefix="/api/v1", tags=["identity"], responses=_PROBLEMS)


@router.get("/me", operation_id="getCurrentUser", response_model=MeView)
async def get_me(user: CurrentUser) -> MeView:
    return MeView(id=user.id, name=user.name, email=user.email)
