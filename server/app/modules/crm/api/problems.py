"""crm's domain errors as RFC 9457 problems, on top of the shared handlers."""

from fastapi import FastAPI, Request
from fastapi.responses import Response

from app.modules.crm.domain.roles import (
    InvalidCursorError,
    InvalidRoleFieldsError,
    RoleAlreadyExistsError,
    RoleNotFoundError,
    StaleRoleError,
    WriteLandedPartlyError,
)
from app.modules.utilities.api.problems import (
    ProblemDetail,
    ProblemError,
    install_base_problem_handlers,
    problem,
)
from app.modules.utilities.api.problems import problem_response as _response

__all__ = ["ProblemError", "install_problem_handlers", "problem"]


def _partial_write(exc: WriteLandedPartlyError) -> ProblemDetail:
    if not exc.landed:
        detail = f"Couldn't save to Attio, so nothing was saved. Try again. ({exc})"
    else:
        detail = (
            f"Saved only partway ({exc}). Already saved: {'; '.join(exc.landed)}. "
            "Retry the save to finish it."
        )
    return ProblemDetail(
        title="Saved partway",
        status=502,
        detail=detail,
        code="partial_write",
        landed=list(exc.landed),
    )


def install_problem_handlers(app: FastAPI) -> None:
    install_base_problem_handlers(app)

    async def not_found(_request: Request, exc: Exception) -> Response:
        return _response(
            ProblemDetail(
                title="Not found",
                status=404,
                detail=f"No live role has id {exc}",
                code="role_not_found",
            )
        )

    async def stale(_request: Request, _exc: Exception) -> Response:
        return _response(
            ProblemDetail(
                title="Out of date",
                status=412,
                detail="Someone else changed this record. Reload it and apply your edit again.",
                code="stale_version",
            )
        )

    async def exists(_request: Request, exc: Exception) -> Response:
        assert isinstance(exc, RoleAlreadyExistsError)
        detail = (
            "A buyer with this domain and sector already exists."
            if exc.kind == "buyer"
            else "A seller with this domain already exists."
        )
        return _response(
            ProblemDetail(
                title="Already exists", status=409, detail=detail, code=f"{exc.kind}_exists"
            )
        )

    async def invalid_fields(_request: Request, exc: Exception) -> Response:
        assert isinstance(exc, InvalidRoleFieldsError)
        return _response(
            ProblemDetail(
                title="Invalid fields",
                status=422,
                detail="Nothing was saved. Fix these fields and try again.",
                code="invalid_fields",
                errors=list(exc.problems),
            )
        )

    async def partial(_request: Request, exc: Exception) -> Response:
        assert isinstance(exc, WriteLandedPartlyError)
        return _response(_partial_write(exc))

    async def invalid_cursor(_request: Request, _exc: Exception) -> Response:
        return _response(
            ProblemDetail(
                title="Invalid cursor",
                status=400,
                detail="The paging cursor is not valid. Reload the list.",
                code="invalid_cursor",
            )
        )

    app.add_exception_handler(RoleNotFoundError, not_found)
    app.add_exception_handler(StaleRoleError, stale)
    app.add_exception_handler(RoleAlreadyExistsError, exists)
    app.add_exception_handler(InvalidRoleFieldsError, invalid_fields)
    app.add_exception_handler(WriteLandedPartlyError, partial)
    app.add_exception_handler(InvalidCursorError, invalid_cursor)
