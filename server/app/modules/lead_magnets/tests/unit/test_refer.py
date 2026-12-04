"""The `/refer` form: request validation, the endpoint's ledger row and lead
event, the empty Attio write, and the two emails.

Fakes sit at the seams the endpoint imports, as `test_analytics_endpoints.py`
explains.
"""

from dataclasses import dataclass, field
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.modules.lead_magnets import bootstrap
from app.modules.lead_magnets.api import analytics as analytics_api
from app.modules.lead_magnets.api import dependencies as deps
from app.modules.lead_magnets.api.refer import endpoints as refer_endpoints
from app.modules.lead_magnets.api.schemas import ReferRequest
from app.modules.lead_magnets.application.shared.email_dispatch import (
    build_confirmation_email,
    build_internal_email,
)
from app.modules.lead_magnets.application.shared.pipelines import Pipelines
from app.modules.lead_magnets.domain.shared.lead_event import LeadEvent
from app.modules.lead_magnets.domain.shared.tool_run import StartedRun, SubjectRefs


def _body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "submission_id": "page-load-1",
        "source": "refer-hero",
        "type": "register",
        "name": "Dana Faris",
        "firm": "Faris Advisory",
        "email": "dana@faris.ae",
        "phone": "+971500000000",
        "privacy": True,
    }
    body.update(overrides)
    return body


@dataclass
class _Settings:
    lead_magnet_report_reads_per_hour: int = 300
    lead_magnet_rate_per_hour: int = 20
    lead_magnet_allowed_origins: str = ""
    lead_magnet_posthog_api_key: str = "phc_test"
    lead_magnet_posthog_host: str = "https://eu.i.posthog.com"


@dataclass
class _World:
    events: list[LeadEvent] = field(default_factory=list)
    recorded: list[dict[str, object]] = field(default_factory=list)
    completed: list[UUID] = field(default_factory=list)
    retry: bool = False


class _Analytics:
    is_test = True

    def __init__(self, world: _World) -> None:
        self._world = world

    async def capture_lead(self, event: LeadEvent) -> None:
        self._world.events.append(event)


class _Session:
    async def commit(self) -> None:
        pass


@pytest.fixture
def world(monkeypatch) -> _World:
    world = _World()

    class _Service:
        async def record_run(self, *, tool, payload, email, domain) -> StartedRun:
            world.recorded.append(
                {"tool": tool, "payload": payload, "email": email, "domain": domain}
            )
            return StartedRun(id=uuid4(), created=not world.retry)

    async def fake_completion(run_id: UUID) -> None:
        world.completed.append(run_id)

    monkeypatch.setattr(analytics_api, "get_settings", lambda: _Settings())
    monkeypatch.setattr(deps, "get_settings", lambda: _Settings())
    monkeypatch.setattr(analytics_api, "build_analytics", lambda: _Analytics(world))
    monkeypatch.setattr(refer_endpoints, "build_submission_service", lambda s: _Service())
    monkeypatch.setattr(refer_endpoints, "run_completion", fake_completion)
    return world


@pytest.fixture
def client(world: _World):
    app = FastAPI()
    app.include_router(refer_endpoints.router)
    app.include_router(analytics_api.router)

    async def fake_session():
        yield _Session()

    app.dependency_overrides[deps.get_session] = fake_session
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_a_submission_is_recorded_once_and_its_lead_is_tracked(client, world) -> None:
    response = client.post("/refer", json=_body(analytics={"visitor_id": "v-1", "consent": True}))

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert len(world.recorded) == 1
    row = world.recorded[0]
    assert row["tool"] == "refer"
    assert row["domain"] is None
    assert row["payload"]["source"] == "refer-hero"
    assert world.completed == [UUID(response.json()["run_id"])]
    assert [(e.event, e.tool, e.submission_id) for e in world.events] == [
        ("lead_submitted", "refer", "page-load-1")
    ]
    assert world.events[0].person is not None
    assert world.events[0].person.company == "Faris Advisory"


@pytest.mark.parametrize(
    "overrides",
    [
        {"privacy": False},
        {"type": "introduce"},
        {"type": "introduce", "owner_consent": False},
        {"type": "other"},
        {"email": "not-an-email"},
        {"full_name": "Dana"},
        {"firm": "   "},
    ],
)
def test_an_invalid_submission_is_rejected_and_not_recorded(client, world, overrides) -> None:
    assert client.post("/refer", json=_body(**overrides)).status_code == 422
    assert world.recorded == []


@pytest.mark.parametrize("missing", ["source", "type", "name", "firm", "email", "phone"])
def test_every_required_field_is_enforced(missing: str) -> None:
    body = _body()
    del body[missing]
    with pytest.raises(ValidationError):
        ReferRequest.model_validate(body)


def test_introducing_with_the_owner_agreed_is_accepted() -> None:
    parsed = ReferRequest.model_validate(_body(type="introduce", owner_consent=True, notes="Hi"))
    assert parsed.owner_consent is True


async def test_refer_has_an_empty_pipeline() -> None:
    pipelines = Pipelines(llm=None, peer_datasets=None)  # type: ignore[arg-type]
    assert await pipelines.run("refer", {}) == {}


async def test_a_referral_writes_nothing_to_attio() -> None:
    class _Boom:
        def __getattr__(self, name: str):
            raise AssertionError(f"Attio touched: {name}")

    writer = bootstrap._RoleAttioWriter(_Boom(), _Boom(), _Boom(), _Boom())  # type: ignore[arg-type]

    assert await writer.write(tool="refer", payload=_body(), ai={}) == SubjectRefs()


def test_the_confirmation_has_its_own_copy_per_type_and_a_book_a_call_link() -> None:
    register = build_confirmation_email("refer", _body())
    introduce = build_confirmation_email("refer", _body(type="introduce", owner_consent=True))

    assert register.subject == introduce.subject
    assert "referral" in register.html and "introduced" in introduce.html
    assert register.html != introduce.html
    for email in (register, introduce):
        assert "Book a Call" in email.html
        assert "https://calendar.app.google/UfXxu6dBkZ8wjhnT6" in email.html


def test_the_internal_notice_carries_the_form_details_and_page_source() -> None:
    payload = _body(
        source="refer-closing",
        type="introduce",
        owner_consent=True,
        notes="<b>Owner</b> is keen",
    )

    notice = build_internal_email("refer", payload, {}, SubjectRefs())

    assert "Faris Advisory" in notice.subject
    for expected in ("Dana Faris", "dana@faris.ae", "+971500000000", "refer-closing", "Introduce"):
        assert expected in notice.html
    assert "<b>Owner</b>" not in notice.html, "notes are user text and must be escaped"
    assert "&lt;b&gt;Owner" in notice.html


def test_the_subject_cannot_carry_a_header_from_the_firm_name() -> None:
    firm = "X" + chr(13) + chr(10) + "Bcc: a@evil.example"
    notice = build_internal_email("refer", _body(firm=firm), {}, SubjectRefs())

    assert chr(10) not in notice.subject and chr(13) not in notice.subject


def test_owner_agreement_is_only_reported_for_an_introduction() -> None:
    register = build_internal_email("refer", _body(), {}, SubjectRefs())
    introduce = build_internal_email(
        "refer", _body(type="introduce", owner_consent=True), {}, SubjectRefs()
    )

    assert "Owner has agreed" not in register.html
    assert "Owner has agreed" in introduce.html


def test_an_exact_retry_returns_the_run_without_emailing_or_counting_again(client, world) -> None:
    world.retry = True

    response = client.post("/refer", json=_body())

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert world.completed == []
    assert world.events == []


def test_the_referral_book_call_link_goes_to_the_seller_calendar_and_is_counted(
    client, world
) -> None:
    response = client.get("/go/book-call/refer?sid=page-load-1", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "https://calendar.app.google/UfXxu6dBkZ8wjhnT6"
    assert [(e.event, e.tool, e.submission_id) for e in world.events] == [
        ("book_call_clicked", "refer", "page-load-1")
    ]
