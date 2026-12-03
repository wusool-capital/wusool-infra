"""A referral submission end to end against a real Postgres: one ledger row,
two emails, and nothing written to Attio or the activity log."""

from sqlalchemy import func, select

from app.models.activity import Activity
from app.models.tool_run import ToolRun
from app.modules.lead_magnets import bootstrap
from app.modules.lead_magnets.application.shared.pipelines import Pipelines
from app.modules.lead_magnets.application.shared.submit import SubmissionService
from app.modules.lead_magnets.persistence.tool_runs_repository import ToolRunsRepository


class _Boom:
    def __getattr__(self, name: str):
        raise AssertionError(f"Attio touched: {name}")


class _Mailer:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(self, **kwargs) -> None:
        self.sent.append(kwargs)


def _payload(submission_id: str) -> dict:
    return {
        "submission_id": submission_id,
        "source": "refer-hero",
        "type": "register",
        "name": "Dana Faris",
        "firm": "Faris Advisory",
        "email": "dana@faris.ae",
        "phone": "+971500000000",
        "notes": None,
        "owner_consent": False,
        "privacy": True,
    }


def _service(session, mailer: _Mailer) -> SubmissionService:
    pipelines = Pipelines(llm=None, peer_datasets=None)  # type: ignore[arg-type]
    return SubmissionService(
        tool_runs=ToolRunsRepository(session),
        attio=bootstrap._RoleAttioWriter(_Boom(), _Boom(), _Boom(), _Boom()),  # type: ignore[arg-type]
        run_ai=pipelines.run,
        fallback=pipelines.fallback,
        mailer=mailer,
        email_from="contact@wusoolcapital.com",
        email_to=["team@wusoolcapital.com"],
    )


async def test_a_referral_is_stored_once_emailed_twice_and_never_reaches_attio(db_session) -> None:
    mailer = _Mailer()
    service = _service(db_session, mailer)
    repo = ToolRunsRepository(db_session)

    first = await service.record_run(
        tool="refer", payload=_payload("refer-e2e-1"), email="dana@faris.ae", domain=None
    )
    retry = await service.record_run(
        tool="refer", payload=_payload("refer-e2e-1"), email="dana@faris.ae", domain=None
    )

    assert first.created is True
    assert retry.created is False
    assert retry.id == first.id, "an exact retry reuses the row"

    run = await repo.get(first.id)
    assert run is not None
    await service.complete(run)

    row = (await db_session.execute(select(ToolRun).where(ToolRun.id == first.id))).scalar_one()
    assert row.status == "succeeded"
    rows = (
        await db_session.execute(
            select(func.count())
            .select_from(ToolRun)
            .where(
                ToolRun.tool == "refer", ToolRun.payload["submission_id"].astext == "refer-e2e-1"
            )
        )
    ).scalar_one()
    assert rows == 1

    assert [m["to"] for m in mailer.sent] == [["dana@faris.ae"], ["team@wusoolcapital.com"]]
    assert mailer.sent[1]["reply_to"] == "dana@faris.ae"
    assert "refer-hero" in mailer.sent[1]["body"]

    activities = (
        await db_session.execute(
            select(func.count()).select_from(Activity).where(Activity.ledger_id == first.id)
        )
    ).scalar_one()
    assert activities == 0, "no CRM subject, so no activity is logged"
