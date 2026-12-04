"""The `/refer` endpoint.

Records the submission, responds, then emails in the background. A referral
never reaches Attio: it is stored in `tool_runs.payload` only.
"""

from fastapi import APIRouter, BackgroundTasks, Depends

from app.modules.lead_magnets.api.analytics import track_lead
from app.modules.lead_magnets.api.dependencies import (
    SessionDep,
    rate_limit,
    require_allowed_origin,
)
from app.modules.lead_magnets.api.schemas import ReferRequest, ReferResponse
from app.modules.lead_magnets.bootstrap import build_submission_service, run_completion

router = APIRouter(
    tags=["lead-magnets"],
    dependencies=[Depends(require_allowed_origin), Depends(rate_limit)],
)


@router.post("/refer", response_model=ReferResponse)
async def refer(
    request: ReferRequest, session: SessionDep, background: BackgroundTasks
) -> ReferResponse:
    """The "Become a referral partner" form."""
    service = build_submission_service(session)
    started = await service.record_run(
        tool="refer",
        payload=request.model_dump(),
        email=request.email,
        domain=None,
    )
    await session.commit()

    # An exact retry reuses the row; the first request already emails and counts it.
    if not started.created:
        return ReferResponse(ok=True, run_id=str(started.id))

    background.add_task(run_completion, started.id)
    track_lead(
        background,
        tool="refer",
        submission_id=request.submission_id,
        analytics=request.analytics,
        name=request.name,
        email=request.email,
        company=request.firm,
    )

    return ReferResponse(ok=True, run_id=str(started.id))
