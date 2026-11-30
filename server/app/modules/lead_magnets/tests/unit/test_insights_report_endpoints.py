"""`/reports/*`: the preview never carries the gated rest, only a reader who
types back the emailed code (or returns with the cookie) gets the whole
report and the PDF, and the Sanity webhook is signed.

No database: the session, ledger and Attio completion are faked at the
composition-root seams the endpoints import, as `test_api_endpoints.py`
explains for the module as a whole.
"""

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.lead_magnets.api import dependencies as deps
from app.modules.lead_magnets.api.insights_report import endpoints
from app.modules.lead_magnets.application.insights_report.unlock import ReportUnlock
from app.modules.lead_magnets.domain.insights_report.report import ReportDocument
from app.modules.lead_magnets.domain.insights_report.report_event import ReportEvent
from app.modules.lead_magnets.domain.insights_report.split import split_report
from app.modules.lead_magnets.domain.insights_report.sync_job import ReportSyncJob
from app.modules.lead_magnets.domain.shared.tool_run import ToolRunRecord
from app.modules.lead_magnets.persistence.unlock_challenges import InMemoryUnlockChallenges

_REST = "GATED-REST-OF-THE-REPORT"
_HTML = "".join(f"<p>part {n} " + "word " * 50 + "</p>" for n in range(3)) + f"<p>{_REST}</p>"
_PDF_URL = "https://cdn.sanity.io/files/proj/production/abc-report.pdf"
_REPORT = ReportDocument(
    document_id="doc-1",
    slug="buyouts-in-the-gcc",
    title="Buyouts in the GCC",
    html=_HTML,
    preview_end=len(split_report(_HTML, share=0.25)[0]),
    pdf_url=_PDF_URL,
)
_OTHER = ReportDocument(
    document_id="doc-1",
    slug="other-report",
    title="Other",
    html=_HTML,
    preview_end=_REPORT.preview_end,
    pdf_url=_PDF_URL,
)
_LIVE_URL = "https://cdn.sanity.io/files/proj/production/abc-live.html"
_LIVE = replace(_REPORT, slug="live-report", interactive_url=_LIVE_URL)
_SECRET = "s3cret"


@dataclass
class _Settings:
    lead_magnet_sanity_project_id: str = "proj"
    lead_magnet_sanity_webhook_secret: str = _SECRET
    lead_magnet_sanity_write_token: str = "write-token"
    lead_magnet_allowed_origins: str = ""
    lead_magnet_rate_per_hour: int = 20
    lead_magnet_report_reads_per_hour: int = 300
    lead_magnet_report_downloads_per_hour: int = 30
    lead_magnet_report_email_otp: bool = True


@dataclass
class _World:
    settings: _Settings = field(default_factory=_Settings)
    recorded: list[dict] = field(default_factory=list)
    completed: list[UUID] = field(default_factory=list)
    runs: dict[UUID, ToolRunRecord] = field(default_factory=dict)
    synced: list[tuple[str | None, str | None]] = field(default_factory=list)
    # Saved report renders by id, `True` once finished.
    report_jobs: dict[UUID, tuple[ReportSyncJob, bool]] = field(default_factory=dict)
    emails: list[tuple[list[str], str, str]] = field(default_factory=list)
    events: list[ReportEvent] = field(default_factory=list)


class _Source:
    def __init__(self, world: _World) -> None:
        self._world = world

    async def get(self, slug: str) -> ReportDocument | None:
        return {r.slug: r for r in (_REPORT, _OTHER, _LIVE)}.get(slug)

    async def refresh(self, slug: str) -> ReportDocument | None:
        return await self.get(slug)


class _Session:
    async def commit(self) -> None:
        pass


@pytest.fixture
def world(monkeypatch) -> _World:
    world = _World()

    class _Service:
        async def record(self, *, tool, payload, email, domain):
            world.recorded.append({"tool": tool, "payload": payload, "domain": domain})
            return uuid4()

    class _ToolRuns:
        async def get(self, run_id):
            return world.runs.get(run_id)

    class _Sync:
        async def sync(self, *, slug, previous_slug):
            world.synced.append((slug, previous_slug))

    class _ReportJobs:
        async def add(self, *, slug, previous_slug):
            job = ReportSyncJob(id=uuid4(), slug=slug, previous_slug=previous_slug, attempt_count=1)
            world.report_jobs[job.id] = (job, False)
            return job

        async def finish(self, job_id):
            world.report_jobs[job_id] = (world.report_jobs[job_id][0], True)

    class _Mailer:
        async def send(
            self, *, to, from_addr, subject, body, is_html=False, reply_to=None, text=None
        ):
            world.emails.append((to, subject, body))

    class _Analytics:
        async def capture(self, event: ReportEvent) -> None:
            world.events.append(event)

    async def fake_completion(run_id: UUID) -> None:
        world.completed.append(run_id)

    unlock = ReportUnlock(
        challenges=InMemoryUnlockChallenges(),
        mailer=_Mailer(),
        email_from="reports@wusoolcapital.com",
        reply_to="contact@wusoolcapital.com",
        ttl_s=600,
    )

    source = _Source(world)
    monkeypatch.setattr(endpoints, "get_settings", lambda: world.settings)
    monkeypatch.setattr(deps, "get_settings", lambda: world.settings)
    monkeypatch.setattr(endpoints, "build_report_source", lambda: source)
    monkeypatch.setattr(endpoints, "build_report_sync", lambda: _Sync())
    monkeypatch.setattr(endpoints, "build_report_sync_jobs", lambda: _ReportJobs())
    monkeypatch.setattr(endpoints, "build_submission_service", lambda session: _Service())
    monkeypatch.setattr(endpoints, "build_tool_runs", lambda session: _ToolRuns())
    monkeypatch.setattr(endpoints, "run_completion", fake_completion)
    monkeypatch.setattr(endpoints, "build_report_unlock", lambda: unlock)
    monkeypatch.setattr(endpoints, "build_analytics", lambda: _Analytics())
    return world


@pytest.fixture
def client(world: _World):
    app = FastAPI()
    app.include_router(endpoints.router)

    async def fake_session():
        yield _Session()

    app.dependency_overrides[deps.get_session] = fake_session
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _sent_code(world: _World) -> str:
    _, subject, _ = world.emails[-1]
    return subject.split(" ", 1)[0]


def _unlock(client, world: _World, *, slug: str = "buyouts-in-the-gcc", **form: str):
    """Both gate steps: request the code, then type it back."""
    body = {"submission_id": "s", "name": "D", "email": "dana@acme.ae", "company": "A", **form}
    sent = client.post(f"/reports/{slug}/unlock", json=body)
    assert sent.status_code == 200, sent.text
    return client.post(
        f"/reports/{slug}/unlock/verify",
        json={"challenge_id": sent.json()["challenge_id"], "code": _sent_code(world)},
    )


def _reader_run(world: _World, slug: str, *, consented: bool = False) -> UUID:
    run_id = uuid4()
    world.runs[run_id] = ToolRunRecord(
        id=run_id,
        tool="insights_report",
        status="succeeded",
        attempt_count=1,
        payload={
            "name": "Dana",
            "email": "dana@acme.ae",
            "company": "Acme",
            "slug": slug,
            "analytics_consent": consented,
        },
        stage=None,
    )
    return run_id


def test_the_preview_never_carries_the_gated_rest(client) -> None:
    response = client.get("/reports/buyouts-in-the-gcc")

    assert response.status_code == 200
    body = response.json()
    assert body["locked"] is True
    assert "part 0" in body["html"]
    assert _REST not in body["html"]
    assert response.headers["cache-control"] == "no-store"


def test_an_interactive_report_never_hands_the_live_file_to_a_locked_reader(client) -> None:
    body = client.get("/reports/live-report").json()

    assert body["locked"] is True
    assert body["interactive_url"] is None
    assert _LIVE_URL not in str(body)


def test_an_unlocked_reader_of_an_interactive_report_gets_the_live_file_and_the_whole_copy(
    client, world
) -> None:
    body = _unlock(client, world, slug="live-report").json()

    assert body["locked"] is False
    assert body["interactive_url"] == _LIVE_URL
    assert _REST in body["html"], "a failed live load must still leave the report readable"


def test_a_plain_report_has_no_interactive_url(client, world) -> None:
    assert _unlock(client, world).json()["interactive_url"] is None


def test_unknown_or_unconfigured_reports_are_404(client, world) -> None:
    assert client.get("/reports/nope").status_code == 404
    assert client.get("/reports/Bad_Slug").status_code == 422
    world.settings.lead_magnet_sanity_project_id = ""
    assert client.get("/reports/buyouts-in-the-gcc").status_code == 404


def test_unlock_only_emails_a_code_and_records_nothing(client, world) -> None:
    response = client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "Dana", "email": "dana@gmail.com"},
    )

    assert response.status_code == 200
    assert set(response.json()) == {"challenge_id"}
    assert "set-cookie" not in response.headers
    ((to, subject, body),) = world.emails
    assert to == ["dana@gmail.com"]
    assert "Buyouts in the GCC" in body and _sent_code(world) in body
    assert world.recorded == [] and world.completed == [], "no lead until the email is proven"


def test_the_right_code_returns_the_whole_report_and_remembers_the_reader(client, world) -> None:
    response = _unlock(client, world, name="Dana", email="dana@gmail.com", company="Acme")

    assert response.status_code == 200
    assert response.json()["locked"] is False
    assert _REST in response.json()["html"]
    assert response.json()["append"] is True, "the reader already holds the preview"
    assert "part 0" not in response.json()["html"]
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"]
    for part in ("wusool_reader=", "HttpOnly", "Secure", "SameSite=lax", "Path=/reports"):
        assert part in cookie
    (recorded,) = world.recorded
    assert recorded["tool"] == "insights_report"
    assert recorded["domain"] is None, "free-mail is accepted, but never becomes an org domain"
    assert recorded["payload"]["slug"] == "buyouts-in-the-gcc"
    assert recorded["payload"]["email"] == "dana@gmail.com"
    assert len(world.completed) == 1


def test_with_email_otp_off_the_unlock_opens_the_report_directly(client, world) -> None:
    world.settings.lead_magnet_report_email_otp = False

    response = client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "Dana", "email": "dana@acme.ae", "company": "Acme"},
    )

    assert response.status_code == 200
    assert response.json()["locked"] is False and _REST in response.json()["html"]
    assert "wusool_reader=" in response.headers["set-cookie"]
    assert world.emails == [], "no code is sent"
    (recorded,) = world.recorded
    assert recorded["payload"]["slug"] == "buyouts-in-the-gcc"
    assert len(world.completed) == 1


def test_a_wrong_code_is_400_and_unlocks_nothing(client, world) -> None:
    sent = client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "D", "email": "dana@acme.ae"},
    )
    wrong = "000000" if _sent_code(world) != "000000" else "111111"

    response = client.post(
        "/reports/buyouts-in-the-gcc/unlock/verify",
        json={"challenge_id": sent.json()["challenge_id"], "code": wrong},
    )

    assert response.status_code == 400
    assert "set-cookie" not in response.headers
    assert world.recorded == []


def test_a_used_or_unknown_challenge_is_410(client, world) -> None:
    assert _unlock(client, world).status_code == 200
    challenge = {"challenge_id": "nope", "code": "123456"}
    response = client.post("/reports/buyouts-in-the-gcc/unlock/verify", json=challenge)
    assert response.status_code == 410


def test_a_failed_save_keeps_the_code_for_a_retry(client, world, monkeypatch) -> None:
    class _DbDown:
        async def record(self, **kwargs):
            raise RuntimeError("db down")

    body = {"submission_id": "s", "name": "D", "email": "dana@acme.ae"}
    sent = client.post("/reports/buyouts-in-the-gcc/unlock", json=body)
    verify = {"challenge_id": sent.json()["challenge_id"], "code": _sent_code(world)}

    with monkeypatch.context() as patch:
        patch.setattr(endpoints, "build_submission_service", lambda session: _DbDown())
        assert (
            client.post("/reports/buyouts-in-the-gcc/unlock/verify", json=verify).status_code == 500
        )

    retry = client.post("/reports/buyouts-in-the-gcc/unlock/verify", json=verify)
    assert retry.status_code == 200
    again = client.post("/reports/buyouts-in-the-gcc/unlock/verify", json=verify)
    assert again.status_code == 410, "spent once the lead is saved"


def test_a_failed_code_email_is_503_not_a_crash(client, world, monkeypatch) -> None:
    class _Down:
        async def send(self, **kwargs):
            raise RuntimeError("ses down")

    monkeypatch.setattr(
        endpoints,
        "build_report_unlock",
        lambda: ReportUnlock(
            challenges=InMemoryUnlockChallenges(),
            mailer=_Down(),
            email_from="x@y.z",
            reply_to="x@y.z",
            ttl_s=600,
        ),
    )
    response = client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "D", "email": "dana@acme.ae"},
    )
    assert response.status_code == 503


@pytest.mark.parametrize(
    "email",
    [
        "not-an-email",
        "dana@acme",
        "dana@@acme.ae",
        "dana acme@acme.ae",
        "<script>@acme.ae",
        "dana@acme..ae",
        "dana@-acme.ae",
        "@acme.ae",
        " dana@acme.ae",
    ],
)
def test_unlock_rejects_anything_that_is_not_an_email(client, email: str) -> None:
    response = client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "D", "email": email, "company": "A"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "email"]


@pytest.mark.parametrize(
    "email", ["dana@acme.ae", "dana.k+reports@mail.acme-group.com", "dana@gmail.com"]
)
def test_unlock_accepts_real_addresses_including_free_mail(client, world, email: str) -> None:
    assert _unlock(client, world, email=email).status_code == 200


def test_unlock_works_without_an_organisation(client, world) -> None:
    body = {"submission_id": "s", "name": "D", "email": "dana@acme.ae"}
    sent = client.post("/reports/buyouts-in-the-gcc/unlock", json=body)
    response = client.post(
        "/reports/buyouts-in-the-gcc/unlock/verify",
        json={"challenge_id": sent.json()["challenge_id"], "code": _sent_code(world)},
    )

    assert response.status_code == 200 and response.json()["locked"] is False
    assert world.recorded[0]["payload"]["company"] == ""


def test_the_pdf_is_locked_until_the_reader_unlocks(client, world) -> None:
    assert client.get("/reports/buyouts-in-the-gcc/pdf", follow_redirects=False).status_code == 403

    client.cookies.set("wusool_reader", str(_reader_run(world, slug="buyouts-in-the-gcc")))
    response = client.get("/reports/buyouts-in-the-gcc/pdf", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == f"{_PDF_URL}?dl=buyouts-in-the-gcc.pdf"
    assert response.headers["cache-control"] == "no-store"
    assert world.recorded == [], "the report this reader unlocked is already one run"


def test_a_report_without_a_printed_pdf_is_a_503_not_a_crash(client, world, monkeypatch) -> None:
    unprinted = replace(_REPORT, pdf_url=None)

    class _Unprinted(_Source):
        async def get(self, slug: str) -> ReportDocument | None:
            return unprinted

    monkeypatch.setattr(endpoints, "build_report_source", lambda: _Unprinted(world))
    client.cookies.set("wusool_reader", str(_reader_run(world, slug="buyouts-in-the-gcc")))

    assert client.get("/reports/buyouts-in-the-gcc/pdf", follow_redirects=False).status_code == 503


def test_a_pdf_of_another_report_records_its_own_read(client, world) -> None:
    reader = _reader_run(world, slug="buyouts-in-the-gcc")
    client.cookies.set("wusool_reader", str(reader))

    assert client.get("/reports/other-report/pdf", follow_redirects=False).status_code == 307

    (recorded,) = world.recorded
    assert recorded["payload"]["submission_id"] == f"{reader}:other-report"
    assert len(world.completed) == 1


def test_a_returning_reader_skips_the_gate_and_logs_one_read_per_new_report(client, world) -> None:
    reader = _reader_run(world, slug="buyouts-in-the-gcc")
    client.cookies.set("wusool_reader", str(reader))

    same = client.get("/reports/buyouts-in-the-gcc")
    other = client.get("/reports/other-report")

    assert same.json()["locked"] is False and _REST in same.json()["html"]
    assert same.json()["append"] is False and "part 0" in same.json()["html"]
    assert other.json()["locked"] is False
    (recorded,) = world.recorded
    assert recorded["payload"]["submission_id"] == f"{reader}:other-report"
    assert recorded["payload"]["email"] == "dana@acme.ae"


def test_an_unknown_reader_cookie_still_sees_the_gate(client) -> None:
    client.cookies.set("wusool_reader", "not-a-uuid")
    assert client.get("/reports/buyouts-in-the-gcc").json()["locked"] is True
    client.cookies.set("wusool_reader", str(uuid4()))
    assert client.get("/reports/buyouts-in-the-gcc").json()["locked"] is True


def _signed(body: bytes) -> dict[str, str]:
    timestamp = str(int(time.time() * 1000))
    digest = hmac.new(_SECRET.encode(), timestamp.encode() + b"." + body, hashlib.sha256).digest()
    signature = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return {"sanity-webhook-signature": f"t={timestamp},v1={signature}"}


def test_the_sanity_webhook_syncs_only_when_signed(client, world) -> None:
    body = json.dumps({"slug": "new-slug", "previousSlug": "old-slug"}).encode()

    unsigned = client.post("/reports/webhooks/sanity", content=body)
    signed = client.post("/reports/webhooks/sanity", content=body, headers=_signed(body))

    assert unsigned.status_code == 401
    assert signed.status_code == 202
    assert world.synced == [("new-slug", "old-slug")]
    ((job, finished),) = world.report_jobs.values()
    assert (job.slug, job.previous_slug, finished) == ("new-slug", "old-slug", True)


def test_a_webhook_whose_render_never_ran_leaves_a_pending_job(client, world, monkeypatch) -> None:
    """A restart between the 202 and the background render: the saved job is what
    the sweeper finds, since Sanity saw a 202 and never retries."""

    async def lost_to_a_restart(sync, jobs, job) -> None:
        pass

    monkeypatch.setattr(endpoints, "run_sync_job", lost_to_a_restart)
    body = json.dumps({"slug": "padel-in-the-gulf", "previousSlug": None}).encode()

    assert (
        client.post("/reports/webhooks/sanity", content=body, headers=_signed(body)).status_code
        == 202
    )

    assert world.synced == []
    ((job, finished),) = world.report_jobs.values()
    assert (job.slug, finished) == ("padel-in-the-gulf", False)


def test_the_webhook_syncs_reports_and_ignores_every_other_type(client, world) -> None:
    """The website reads Insights from Sanity itself, so only a report needs work here."""
    for payload in (
        {"type": "insights", "slug": "exit-guide", "previousSlug": None},
        {"type": "teamMember", "slug": "someone", "previousSlug": None},
        {"type": "report", "slug": "buyouts", "previousSlug": None, "featuredChanged": True},
    ):
        body = json.dumps(payload).encode()
        assert (
            client.post("/reports/webhooks/sanity", content=body, headers=_signed(body)).status_code
            == 202
        )

    assert world.synced == [("buyouts", None)]
    assert [job.slug for job, _ in world.report_jobs.values()] == ["buyouts"]


def test_the_sanity_webhook_is_off_until_configured(client, world) -> None:
    world.settings.lead_magnet_sanity_write_token = ""
    body = b"{}"
    assert (
        client.post("/reports/webhooks/sanity", content=body, headers=_signed(body)).status_code
        == 503
    )


def test_report_page_views_have_their_own_per_ip_limit(client, world) -> None:
    world.settings.lead_magnet_report_reads_per_hour = 2

    statuses = [client.get("/reports/buyouts-in-the-gcc").status_code for _ in range(3)]

    assert statuses == [200, 200, 429]


def test_pdf_downloads_have_their_own_per_ip_limit_apart_from_the_unlock(client, world) -> None:
    world.settings.lead_magnet_report_downloads_per_hour = 1
    client.cookies.set("wusool_reader", str(_reader_run(world, slug="buyouts-in-the-gcc")))

    downloads = [
        client.get("/reports/buyouts-in-the-gcc/pdf", follow_redirects=False).status_code
        for _ in range(2)
    ]
    unlock = client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "D", "email": "dana@acme.ae"},
    )

    assert downloads == [307, 429]
    assert unlock.status_code == 200, "downloading never uses up the unlock budget"


def _sent(world: _World) -> list[tuple[str, str | None]]:
    return [(e.event, e.format) for e in world.events]


def test_unlock_and_verify_each_send_one_posthog_event(client, world) -> None:
    client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "Dana", "email": "Dana@Acme.ae", "company": "Acme"},
    )
    assert _sent(world) == [("report_code_requested", None)]

    _unlock(client, world, name="Dana", email="dana@acme.ae", company="Acme")

    requested, again, unlocked = world.events
    assert again.event == "report_code_requested"
    assert unlocked.event == "report_unlocked"
    assert (unlocked.name, unlocked.email, unlocked.company) == ("Dana", "dana@acme.ae", "Acme")
    assert (unlocked.slug, unlocked.report_title) == ("buyouts-in-the-gcc", "Buyouts in the GCC")
    assert unlocked.domain == "acme.ae"
    assert unlocked.email_verified is True
    assert requested.at.tzinfo is not None


def test_a_failed_code_email_sends_no_event(client, world, monkeypatch) -> None:
    class _Down:
        async def send(self, **kwargs):
            raise RuntimeError("ses down")

    monkeypatch.setattr(
        endpoints,
        "build_report_unlock",
        lambda: ReportUnlock(
            challenges=InMemoryUnlockChallenges(),
            mailer=_Down(),
            email_from="x@y.z",
            reply_to="x@y.z",
            ttl_s=600,
        ),
    )
    client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "D", "email": "dana@acme.ae"},
    )
    assert world.events == []


def test_with_email_otp_off_only_the_unlock_is_sent(client, world) -> None:
    world.settings.lead_magnet_report_email_otp = False
    client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "Dana", "email": "dana@acme.ae", "company": "Acme"},
    )
    assert _sent(world) == [("report_unlocked", None)]
    assert world.events[0].email_verified is False, "nobody proved the address is theirs"


def test_a_broken_analytics_client_never_fails_the_reader(client, world, monkeypatch) -> None:
    def broken() -> None:
        raise RuntimeError("analytics down")

    monkeypatch.setattr(endpoints, "build_analytics", broken)
    world.settings.lead_magnet_report_email_otp = False

    response = client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "s", "name": "Dana", "email": "dana@acme.ae", "company": "Acme"},
    )

    assert response.status_code == 200
    assert "wusool_reader=" in response.headers["set-cookie"]
    assert len(world.recorded) == 1 and len(world.completed) == 1


def test_a_known_reader_sends_a_view_for_each_page_and_pdf(client, world) -> None:
    assert client.get("/reports/buyouts-in-the-gcc").json()["locked"] is True
    assert world.events == [], "an anonymous preview is not a view"

    client.cookies.set("wusool_reader", str(_reader_run(world, slug="buyouts-in-the-gcc")))
    client.get("/reports/buyouts-in-the-gcc")
    client.get("/reports/buyouts-in-the-gcc")
    client.get("/reports/other-report/pdf", follow_redirects=False)

    assert _sent(world) == [
        ("report_viewed", "html"),
        ("report_viewed", "html"),
        ("report_viewed", "pdf"),
    ]
    view = world.events[-1]
    assert (view.email, view.slug, view.report_title) == ("dana@acme.ae", "other-report", "Other")


def _unlock_with_analytics(client, world: _World, analytics: dict[str, object]):
    body = {
        "submission_id": "s",
        "name": "Dana",
        "email": "dana@acme.ae",
        "company": "Acme",
        "analytics": analytics,
    }
    sent = client.post("/reports/buyouts-in-the-gcc/unlock", json=body)
    assert sent.status_code == 200, sent.text
    return client.post(
        "/reports/buyouts-in-the-gcc/unlock/verify",
        json={"challenge_id": sent.json()["challenge_id"], "code": _sent_code(world)},
    )


def test_a_consented_unlock_carries_the_visitor_through_the_code_step(client, world) -> None:
    response = _unlock_with_analytics(
        client, world, {"visitor_id": "anon-1", "consent": True, "utm": {"source": "linkedin"}}
    )

    assert response.status_code == 200
    unlocked = world.events[-1]
    assert unlocked.event == "report_unlocked" and unlocked.visitor_id == "anon-1"
    stored = world.recorded[0]["payload"]
    assert stored["visitor_id"] == "anon-1"
    assert stored["utm"]["source"] == "linkedin"


def test_an_unlock_that_declined_tracking_sends_no_visitor_id(client, world) -> None:
    response = _unlock_with_analytics(
        client, world, {"visitor_id": "anon-1", "consent": False, "utm": {"source": "linkedin"}}
    )

    assert response.status_code == 200
    assert world.events[-1].visitor_id is None
    stored = world.recorded[0]["payload"]
    assert stored["visitor_id"] is None and stored["utm"]["source"] == "linkedin"


def test_with_the_email_code_off_the_visitor_is_never_linked(client, world) -> None:
    world.settings.lead_magnet_report_email_otp = False

    client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={
            "submission_id": "s",
            "name": "Dana",
            "email": "dana@acme.ae",
            "analytics": {"visitor_id": "anon-1", "consent": True},
        },
    )

    assert world.events[0].visitor_id is None, "an unproven address can't claim a visitor"


def test_the_privacy_tick_is_recorded_with_the_lead(client, world) -> None:
    response = _unlock(client, world, consent=True)

    assert response.status_code == 200
    assert world.recorded[0]["payload"]["consent"] is True


def test_a_request_without_the_tick_still_works_for_older_pages(client, world) -> None:
    response = _unlock(client, world)

    assert response.status_code == 200
    assert world.recorded[0]["payload"]["consent"] is False


def test_a_visitor_who_did_not_accept_tracking_is_counted_without_being_named(
    client, world
) -> None:
    client.post(
        "/reports/buyouts-in-the-gcc/unlock",
        json={"submission_id": "page-load-7", "name": "Dana", "email": "dana@acme.ae"},
    )
    verify = {
        "challenge_id": client.post(
            "/reports/buyouts-in-the-gcc/unlock",
            json={"submission_id": "page-load-7", "name": "Dana", "email": "dana@acme.ae"},
        ).json()["challenge_id"],
        "code": _sent_code(world),
    }
    client.post("/reports/buyouts-in-the-gcc/unlock/verify", json=verify)

    requested, requested_again, unlocked = world.events
    assert [e.identified for e in (requested, requested_again, unlocked)] == [False] * 3
    assert {e.anonymous_id for e in (requested, requested_again, unlocked)} == {"page-load-7"}
    assert world.recorded[0]["payload"]["analytics_consent"] is False


def test_a_visitor_who_accepted_tracking_is_named_in_the_report_events(client, world) -> None:
    _unlock_with_analytics(client, world, {"consent": True, "visitor_id": "anon-1"})

    assert [e.identified for e in world.events] == [True, True]
    assert world.recorded[0]["payload"]["analytics_consent"] is True


def test_a_return_view_follows_the_choice_saved_at_unlock(client, world) -> None:
    client.cookies.set(
        "wusool_reader", str(_reader_run(world, slug="buyouts-in-the-gcc", consented=True))
    )
    client.get("/reports/buyouts-in-the-gcc")
    client.cookies.set(
        "wusool_reader", str(_reader_run(world, slug="buyouts-in-the-gcc", consented=False))
    )
    client.get("/reports/buyouts-in-the-gcc")

    assert [e.identified for e in world.events] == [True, False]
