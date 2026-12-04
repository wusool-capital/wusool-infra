"""The one composed application-layer facade for this module.

`bootstrap.py` builds exactly one of these per request or background job;
callers no longer construct `Pipelines` and `SubmissionService` separately
and wire one into the other by hand. Contains no business logic of its
own — both methods are a one-line delegation to `self._submissions`, which
is where the write contract actually lives.
"""

from uuid import UUID

from app.modules.lead_magnets.application.shared.base import ServiceBase
from app.modules.lead_magnets.domain.shared.tool_run import StartedRun, Tool, ToolRunRecord
from app.modules.utilities.domain.json_types import JsonObject


class LeadMagnetService(ServiceBase):
    async def record(
        self,
        *,
        tool: Tool,
        payload: JsonObject,
        email: str | None,
        domain: str | None,
    ) -> UUID:
        return await self._submissions.record(
            tool=tool,
            payload=payload,
            email=email,
            domain=domain,
        )

    async def record_run(
        self,
        *,
        tool: Tool,
        payload: JsonObject,
        email: str | None,
        domain: str | None,
    ) -> StartedRun:
        return await self._submissions.record_run(
            tool=tool, payload=payload, email=email, domain=domain
        )

    async def store_ai(self, run_id: UUID, ai: JsonObject) -> None:
        await self._submissions.store_ai(run_id, ai)

    async def complete(self, run: ToolRunRecord) -> None:
        await self._submissions.complete(run)
