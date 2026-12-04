"""RFC 9457 problem responses for `/api/v1`: one shape for every module's errors.

Shared so `crm`, `identity` and later modules raise and render the same body;
each module adds handlers for its own domain errors on top.
"""

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

PROBLEM_MEDIA_TYPE = "application/problem+json"
API_PREFIX = "/api/v1"


class ProblemDetail(BaseModel):
    """RFC 9457 problem details; `code` is stable and meant for the Engine to branch on."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    code: str
    errors: list[str] = Field(default_factory=list)
    # What a failed multi-step write already saved.
    landed: list[str] = Field(default_factory=list)


class ProblemError(Exception):
    def __init__(self, problem: ProblemDetail) -> None:
        super().__init__(problem.detail)
        self.problem = problem


def problem(
    status: int,
    code: str,
    title: str,
    detail: str,
    *,
    errors: list[str] | None = None,
    landed: list[str] | None = None,
) -> ProblemError:
    return ProblemError(
        ProblemDetail(
            title=title,
            status=status,
            detail=detail,
            code=code,
            errors=errors or [],
            landed=landed or [],
        )
    )


def problem_response(problem_detail: ProblemDetail) -> JSONResponse:
    return JSONResponse(
        status_code=problem_detail.status,
        content=jsonable_encoder(problem_detail),
        media_type=PROBLEM_MEDIA_TYPE,
    )


def install_base_problem_handlers(app: FastAPI) -> None:
    """Explicit problems and request validation; idempotent per app."""

    async def explicit(_request: Request, exc: Exception) -> Response:
        assert isinstance(exc, ProblemError)
        return problem_response(exc.problem)

    async def validation(request: Request, exc: Exception) -> Response:
        assert isinstance(exc, RequestValidationError)
        if not request.url.path.startswith(API_PREFIX):
            return await request_validation_exception_handler(request, exc)
        errors = [
            f"{'.'.join(str(part) for part in error['loc'][1:])}: {error['msg']}".lstrip(": ")
            for error in exc.errors()
        ]
        return problem_response(
            ProblemDetail(
                title="Invalid request",
                status=422,
                detail="The request was not valid.",
                code="invalid_request",
                errors=errors,
            )
        )

    app.add_exception_handler(ProblemError, explicit)
    app.add_exception_handler(RequestValidationError, validation)
