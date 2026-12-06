"""The one deployed entrypoint for this Slack bot — a single process serving
all 12 commands: `/find-match` (matching_engine module), `/check-buyer`
(discrepancies module), `/enrich-seller`/`/enrich-buyer` (enrichment
module), `/edit-seller`/`/edit-buyer`/`/add-seller`/`/add-buyer`/
`/bulk-seller`/`/bulk-buyer` (ddl_commands module), and
`/toolkit-help`/`/toolkit-status` (answered directly here, since neither is
owned by any one module) — plus the
`meetings` module's `/desktop/*` REST surface for the WusoolScribe desktop
app (transcript ingestion, summarization, status polling; no Slack
command).

Builds **one** `AsyncApp` and registers both Slack modules' handlers against
it, so Slack's one-interactivity-URL-per-app requirement is satisfied by
construction, not by convention. Neither Slack module's own
`bootstrap.create_app()` is used here — each exists for running that module
standalone (its own test suite) — this file is what actually gets deployed.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from functools import lru_cache
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slack_bolt.adapter.fastapi.async_handler import AsyncSlackRequestHandler
from slack_bolt.async_app import AsyncApp
from slack_bolt.context.ack.async_ack import AsyncAck
from slack_bolt.response import BoltResponse
from slack_sdk.web.async_client import AsyncWebClient

from app.modules.attio import attio_is_test
from app.modules.connections import desktop_router as connections_desktop_router
from app.modules.connections import router as connections_router
from app.modules.crm import configure_role_writer
from app.modules.crm import install_problem_handlers as install_crm_problem_handlers
from app.modules.crm import router as crm_router
from app.modules.ddl_commands.api.attio_sync import router as attio_sync_router
from app.modules.ddl_commands.api.dependencies import configure_edit_gate_port
from app.modules.ddl_commands.api.slack.handlers import (
    register_handlers as register_ddl_commands_handlers,
)
from app.modules.ddl_commands.persistence.database import (
    import_all_models as import_ddl_commands_models,
)
from app.modules.ddl_commands.providers.crm.role_writer_adapter import DdlCommandsRoleWriter
from app.modules.ddl_commands.providers.discovery.seller_draft_adapter import (
    DdlCommandsSellerDraftAdapter,
)
from app.modules.ddl_commands.providers.discovery.seller_writer_adapter import (
    DdlCommandsSellerWriterAdapter,
)
from app.modules.ddl_commands.providers.enrichment.review_adapter import DdlCommandsReviewAdapter
from app.modules.ddl_commands.providers.matching_engine.seller_edit_adapter import (
    DdlCommandsSellerEditAdapter,
)
from app.modules.discovery.api.dependencies import (
    configure_seller_draft_port,
    configure_seller_writer_port,
)
from app.modules.discovery.api.slack.handlers import (
    register_handlers as register_discovery_handlers,
)
from app.modules.discrepancies import configure_criteria_reader_port
from app.modules.discrepancies.api.slack.handlers import (
    register_handlers as register_discrepancies_handlers,
)
from app.modules.engine import router as engine_router
from app.modules.enrichment.api.dependencies import configure_review_port
from app.modules.enrichment.api.slack.handlers import (
    register_handlers as register_enrichment_handlers,
)
from app.modules.identity import desktop_router as identity_desktop_router
from app.modules.identity import install_identity_problem_handlers
from app.modules.identity import router as identity_router
from app.modules.interactions.bootstrap import run_interactions_forever
from app.modules.lead_magnets.api.cors import LeadMagnetCors
from app.modules.lead_magnets.api.router import router as lead_magnets_router
from app.modules.lead_magnets.api.static import ToolStatic, static_dir
from app.modules.lead_magnets.bootstrap import run_sweeper_forever, shutdown_analytics
from app.modules.matching_engine.api.dependencies import configure_seller_edit_port
from app.modules.matching_engine.api.http.auth_routes import router as web_auth_router
from app.modules.matching_engine.api.http.routes import router as find_match_web_router
from app.modules.matching_engine.api.http.spa import mount_web_app, web_app_dist
from app.modules.matching_engine.api.slack.edit_gate import MatchingEngineEditGate
from app.modules.matching_engine.api.slack.handlers import (
    register_handlers as register_matching_engine_handlers,
)
from app.modules.matching_engine.config import get_settings
from app.modules.matching_engine.persistence.database import check_database_connectivity
from app.modules.matching_engine.persistence.database import (
    import_all_models as import_matching_engine_models,
)
from app.modules.matching_engine.providers.discrepancies.criteria_reader_adapter import (
    MatchingEngineCriteriaReaderAdapter,
)
from app.modules.mcp import build_mcp_app
from app.modules.meetings.api.router import router as meetings_router
from app.modules.meetings.persistence.database import (
    import_all_models as import_meetings_models,
)
from app.modules.notifications import SlackCommandPayload, build_bolt_app
from app.modules.utilities.api.handlers import register_exception_handlers
from app.modules.utilities.domain.logging import configure_logging, log_context

settings = get_settings()
configure_logging(settings.log_level)
import_matching_engine_models()
import_ddl_commands_models()
import_meetings_models()

# Cross-module wiring for EnrichmentReviewPort/SellerDraftPort/SellerWriterPort: enrichment
# and discovery each declare a Port and never import ddl_commands themselves
# (the dependency edge points ddl_commands -> {enrichment, discovery}); this
# is the composition root that already imports both sides, so it is where
# the two get connected — see enrichment/discovery's own `__init__.py`.
configure_review_port(DdlCommandsReviewAdapter())
configure_seller_draft_port(DdlCommandsSellerDraftAdapter())
configure_seller_writer_port(DdlCommandsSellerWriterAdapter())
# `crm` never imports `ddl_commands` (the edge points the other way), so its writer is wired here.
configure_role_writer(DdlCommandsRoleWriter())
# `discrepancies` never imports `matching_engine` (the dependency edge
# points the other way) — this is the composition root that already
# imports both sides, so it wires the Port here.
configure_criteria_reader_port(MatchingEngineCriteriaReaderAdapter())
# `matching_engine` never imports `ddl_commands`: the popup an edit form can be
# opened from lives there, so this wires the Port the other way round.
configure_edit_gate_port(MatchingEngineEditGate())
# Saving web research goes through `/edit-seller`'s write, owned by `ddl_commands`.
configure_seller_edit_port(DdlCommandsSellerEditAdapter())

# Which service owns each command/interaction trigger Slack can send. Bolt's
# own global error handler always logs a caught exception under its own
# `slack_bolt.AsyncApp` logger, with no indication of which command or
# action actually failed short of reading the full traceback — this map lets
# the handler below say so explicitly.
_SERVICE_BY_TRIGGER: dict[str, str] = {
    "/find-match": "matching-engine",
    "/check-buyer": "discrepancies",
    "/edit-seller": "ddl-commands",
    "/edit-buyer": "ddl-commands",
    "/add-seller": "ddl-commands",
    "/add-buyer": "ddl-commands",
    "/bulk-seller": "ddl-commands",
    "/bulk-buyer": "ddl-commands",
    "/enrich-seller": "enrichment",
    "/enrich-buyer": "enrichment",
    "/toolkit-help": "help",
    "/toolkit-status": "status",
}
_UNKNOWN_TRIGGER = "unknown"
_slack_dispatch_logger = logging.getLogger("toolkit.slack_dispatch")

# Process start, for `/toolkit-status`'s uptime — read once at import
# time, not per request.
_BOOT_TIME = time.monotonic()

# (command, usage hint, description) for every command Slack can route to
# this app — kept here, not in any one module, since no single module owns
# the full list. Order matches `docs/dev/SLACK_APP_SETUP.md`'s table; keep
# both in sync when a command is added, removed, or renamed.
_COMMAND_HELP: tuple[tuple[str, str, str], ...] = (
    ("/find-match", "<buyer org name>", "Find and score buyer-seller matches."),
    (
        "/check-buyer",
        "<buyer org name>",
        "Check a buyer's stored criteria for conflicts or missing data.",
    ),
    (
        "/enrich-seller",
        "<seller org name>",
        "Research and fill missing seller fields from public sources.",
    ),
    (
        "/enrich-buyer",
        "<buyer org name>",
        "Research and fill missing buyer fields from public sources.",
    ),
    ("/edit-seller", "<seller org name>", "Edit an existing seller profile."),
    ("/edit-buyer", "<buyer org name>", "Edit an existing buyer profile."),
    ("/add-seller", "<organization name>", "Add a new seller."),
    ("/add-buyer", "<organization name>", "Add a new buyer."),
    ("/bulk-seller", "", "Add many sellers from a CSV or Excel file."),
    ("/bulk-buyer", "", "Add many buyers from a CSV or Excel file."),
    ("/toolkit-status", "", "Show the bot's uptime, database, and Attio mode."),
    ("/toolkit-help", "", "List every command and how to use it."),
)

# Bolt's own `ack_timeout` is 3s; warn a little under it so a request that is
# merely close to the edge still shows up before it starts failing outright.
_ACK_BUDGET_MS = 2500


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    """One SOURCE Attio workspace serves both environments and ATTIO_IS_TEST
    is the only thing separating them, so state it in the first lines of
    every boot rather than leaving it to be discovered in a later data
    audit. It defaults to test, so a prod deploy that never set it says so
    loudly here.

    Read at startup, not at import: `attio.get_settings()` is `lru_cache`d,
    and reading it while this module is merely being imported would freeze
    the value before a caller (a test, a script) could configure it.
    """
    if attio_is_test():
        logging.getLogger("app").warning(
            "ATTIO_IS_TEST=true — Attio writes are stamped is_test, and inbound Attio "
            "webhooks are ignored: this instance does not mirror Attio into Postgres"
        )
    else:
        logging.getLogger("app").info("ATTIO_IS_TEST=false — this instance owns production records")

    # Drains any lead-magnet submission the write contract left unfinished
    # (a failed AI/Attio call) without waiting for a request to trigger it.
    # See `lead_magnets/application/shared/sweeper.py`.
    sweeper_task = asyncio.create_task(run_sweeper_forever())
    # Reads Gmail and Calendar into Postgres. Returns at once unless INTERACTIONS_ENABLED is set.
    interactions_task = asyncio.create_task(run_interactions_forever())
    try:
        async with AsyncExitStack() as stack:
            if _mcp is not None:
                # Runs the SDK's transport, which every /mcp request needs.
                await stack.enter_async_context(_mcp.server.session_manager.run())
            yield
    finally:
        sweeper_task.cancel()
        interactions_task.cancel()
        with suppress(asyncio.CancelledError):
            await sweeper_task
        with suppress(asyncio.CancelledError):
            await interactions_task
        await shutdown_analytics()


app = FastAPI(title="Wusool Toolkit Bot", lifespan=_lifespan)
register_exception_handlers(app)
app.include_router(attio_sync_router)
app.include_router(meetings_router)
# The four lead-magnet tools. Served on this same container behind a second
# Caddy hostname (see modules/toolkit-ec2's `extra_hostnames`), not a
# separate app.
app.include_router(lead_magnets_router)
# The web find-match app's API (`client/`); disabled until WEB_API_KEY is set.
app.include_router(web_auth_router)
app.include_router(find_match_web_router)
# The Engine frontend's API (`engine-frontend/`), behind Google sign-in; off until configured.
app.include_router(identity_router)
app.include_router(identity_desktop_router)
app.include_router(connections_router)
app.include_router(connections_desktop_router)
app.include_router(crm_router)
app.include_router(engine_router)
install_crm_problem_handlers(app)
install_identity_problem_handlers(app)
# The Wusool MCP for Claude (`/mcp`, its OAuth endpoints and metadata); off until configured.
# Above the catch-all static mount below, which would otherwise claim these paths.
_mcp = build_mcp_app()
if _mcp is not None:
    app.router.routes.extend(_mcp.routes)
if settings.web_allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.web_allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
# After the block above: the newest middleware is outermost, so a lead-magnet
# preflight is answered here before the web app's CORS can reject it.
app.add_middleware(LeadMagnetCors)


@app.exception_handler(Exception)
async def _log_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    """Catches anything that isn't an `AppError` — without this, a route
    exception escapes to Starlette's default handler and bypasses our
    formatter/logger entirely."""
    _slack_dispatch_logger.error(
        "Unhandled exception on %s %s", request.method, request.url.path, exc_info=exc
    )
    return JSONResponse(status_code=500, content={"detail": "internal server error"})


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness check. Does not touch the database."""
    return {"status": "ok"}


async def _readiness() -> JSONResponse:
    """Readiness check. Confirms database connectivity via `SELECT 1`.

    Both modules connect to the same `DATABASE_URL` with their own
    independent engine/session — checking one is sufficient to confirm the
    database itself is reachable from this process.
    """
    try:
        await check_database_connectivity()
    except Exception:
        _slack_dispatch_logger.error("Readiness check failed", exc_info=True)
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200, content={"status": "ready"})


@app.get("/readiness")
async def readiness() -> JSONResponse:
    return await _readiness()


@app.get("/ready")
async def ready() -> JSONResponse:
    """Alias for `/readiness`."""
    return await _readiness()


def _extract_trigger(body: dict[str, Any]) -> str:
    """Best-effort: which slash command, block action, or view submission
    this payload came from. Slack's payload shape differs by interaction
    type, so check each in turn rather than assuming one key exists.
    """
    if command := body.get("command"):
        return command
    if actions := body.get("actions"):
        if action_id := actions[0].get("action_id"):
            return action_id
    if callback_id := body.get("view", {}).get("callback_id"):
        return callback_id
    return _UNKNOWN_TRIGGER


def _help_line(command: str, usage_hint: str, description: str) -> str:
    invocation = f"{command} {usage_hint}".strip()
    return f"• `{invocation}` — {description}"


def _register_help_command(bolt_app: AsyncApp) -> None:
    @bolt_app.command("/toolkit-help")
    async def handle_help(
        ack: AsyncAck, command: SlackCommandPayload, client: AsyncWebClient
    ) -> None:
        await ack()
        lines = "\n".join(_help_line(*entry) for entry in _COMMAND_HELP)
        await client.chat_postEphemeral(
            channel=command["channel_id"],
            user=command["user_id"],
            text=f"*Available commands:*\n{lines}",
        )


def _format_uptime(seconds: float) -> str:
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _register_status_command(bolt_app: AsyncApp) -> None:
    @bolt_app.command("/toolkit-status")
    async def handle_status(
        ack: AsyncAck, command: SlackCommandPayload, client: AsyncWebClient
    ) -> None:
        await ack()
        try:
            await check_database_connectivity()
            db_status = "reachable"
        except Exception:
            _slack_dispatch_logger.error("status_db_check_failed", exc_info=True)
            db_status = "unreachable"

        text = (
            "*Bot status:*\n"
            f"• Environment: `{settings.app_env}`\n"
            f"• Uptime: {_format_uptime(time.monotonic() - _BOOT_TIME)}\n"
            f"• Database: {db_status}\n"
            f"• Attio: {'test' if attio_is_test() else 'production'}"
        )
        await client.chat_postEphemeral(
            channel=command["channel_id"], user=command["user_id"], text=text
        )


def _register_all_handlers(bolt_app: AsyncApp) -> None:
    register_matching_engine_handlers(bolt_app)
    register_ddl_commands_handlers(bolt_app)
    register_enrichment_handlers(bolt_app)
    register_discovery_handlers(bolt_app)
    register_discrepancies_handlers(bolt_app)
    _register_help_command(bolt_app)
    _register_status_command(bolt_app)


@lru_cache
def _bolt_app() -> AsyncApp:
    bolt_app = build_bolt_app(
        settings.slack_bot_token, settings.slack_signing_secret, _register_all_handlers
    )

    @bolt_app.middleware
    async def _set_log_context(
        body: dict[str, Any], next: Callable[[], Awaitable[BoltResponse]]
    ) -> None:
        """Tags every log line emitted while handling this request with
        which command/action triggered it and who sent it — set once here
        rather than threading it through every handler."""
        trigger = _extract_trigger(body)
        token = log_context.set(
            {
                "trigger": trigger,
                "slack_service": _SERVICE_BY_TRIGGER.get(trigger, _UNKNOWN_TRIGGER),
                "user_id": body.get("user_id") or (body.get("user") or {}).get("id"),
                "channel_id": body.get("channel_id") or (body.get("channel") or {}).get("id"),
            }
        )
        started = time.monotonic()
        try:
            await next()
        finally:
            # `next()` returns when the listener calls `ack()`, not when it
            # finishes — so this measures ack latency specifically. That's the
            # number Slack budgets 3s for. Overrun it on a view submission and
            # Bolt's runner stops waiting, logs only at WARNING under its own
            # logger, and returns an empty 200: no exception, so the
            # `@bolt_app.error` handler below never fires and the operator just
            # sees Slack's "We had some trouble connecting". Log it here or it
            # is invisible.
            elapsed_ms = (time.monotonic() - started) * 1000
            if elapsed_ms > _ACK_BUDGET_MS:
                _slack_dispatch_logger.warning(
                    "Slow ack for %s: %.0fms (Slack abandons the request at 3000ms)",
                    trigger,
                    elapsed_ms,
                )
            log_context.reset(token)

    @bolt_app.error
    async def _log_uncaught_listener_error(error: Exception, body: dict[str, Any]) -> None:
        trigger = _extract_trigger(body)
        service = _SERVICE_BY_TRIGGER.get(trigger, _UNKNOWN_TRIGGER)
        _slack_dispatch_logger.error(
            "[%s] Slack listener failed for %s", service, trigger, exc_info=error
        )

    return bolt_app


@lru_cache
def _slack_request_handler() -> AsyncSlackRequestHandler:
    return AsyncSlackRequestHandler(_bolt_app())


@app.post("/slack/events")
async def slack_events(req: Request) -> Response:
    """The one Slack callback endpoint for all 10 commands. Signature
    verification happens inside Bolt via `SLACK_SIGNING_SECRET` — never
    trust a payload without it.
    """
    return await _slack_request_handler().handle(req)


# The web find-match app. Above the catch-all below, which would otherwise claim /app.
_web_app_dist = web_app_dist(Path(__file__).resolve().parent)
if _web_app_dist is not None:
    mount_web_app(app, _web_app_dist)

# Last: a catch-all, so it never shadows /health, /readiness, /ready,
# /slack/events, /webhooks/attio, or /desktop/* — all registered above.
# Static-file behind a trailing-slash directory path only ever matches a
# request no earlier route claimed (verified against exact-path routes
# like GET /readiness, which is unrelated to the readiness *tool* served
# at /readiness/ — no collision, confirmed live: the two differ only by
# the trailing slash and Starlette's exact-path matching keeps them apart).
app.mount("/", ToolStatic(directory=static_dir(), html=True), name="lead_magnet_tools")


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        log_config=None,
    )
