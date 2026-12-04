"""identity's domain errors as RFC 9457 problems, on top of the shared handlers."""

from fastapi import FastAPI, Request
from fastapi.responses import Response

from app.modules.identity.domain.errors import ProfileUnavailableError, StaleProfileError
from app.modules.utilities.api.problems import ProblemDetail, install_base_problem_handlers
from app.modules.utilities.api.problems import problem_response as _response


def install_identity_problem_handlers(app: FastAPI) -> None:
    install_base_problem_handlers(app)

    async def stale(_request: Request, _exc: Exception) -> Response:
        return _response(
            ProblemDetail(
                title="Out of date",
                status=412,
                detail="Your profile changed since you loaded it. Reload and apply again.",
                code="stale_version",
            )
        )

    async def unavailable(_request: Request, _exc: Exception) -> Response:
        return _response(
            ProblemDetail(
                title="No profile",
                status=409,
                detail="There is no team profile to edit for this account. Ask an admin.",
                code="profile_unavailable",
            )
        )

    app.add_exception_handler(StaleProfileError, stale)
    app.add_exception_handler(ProfileUnavailableError, unavailable)
