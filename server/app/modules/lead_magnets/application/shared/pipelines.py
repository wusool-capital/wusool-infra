"""Per-tool AI pipelines, dispatched by tool name.

Deliberately not closures captured in a request handler. A run has to be
resumable by the sweeper, in a different process with nothing but the
`tool_runs` row — so everything a pipeline needs must come from `payload`,
and the dispatch must be reachable without the original request.

Benchmark's "AI" pipeline calls no model at all: its result is the
deterministic peer scoring. It goes through the same stage anyway so there
is one write contract rather than a second path for the one tool that does
not need one.
"""

import logging
from dataclasses import asdict, dataclass

from app.modules.lead_magnets.application.shared.ports import LeadLLMPort, PeerDatasetPort
from app.modules.lead_magnets.domain.benchmark.benchmark_submission import (
    BenchmarkInputs,
    BenchmarkResult,
    evaluate,
)
from app.modules.lead_magnets.domain.benchmark.peer_dataset import PeerDataset
from app.modules.lead_magnets.domain.readiness.readiness import (
    ReadinessAnswers,
    build_advisory_content,
    merge_advisory,
    revenue_range_midpoint_usd,
)
from app.modules.lead_magnets.domain.shared.attio_values import (
    benchmark_values,
    buyer_values,
    get_started_values,
    readiness_values,
    valuation_values,
)
from app.modules.lead_magnets.domain.shared.prompts import (
    buyer_qualification_prompt,
    readiness_advisory_prompt,
    readiness_score_prompt,
)
from app.modules.lead_magnets.domain.shared.schemas import (
    BenchmarkPayload,
    BuyerNetworkPayload,
    BuyerValuesInput,
    GetStartedPayload,
    ReadinessPayload,
    ReadinessResult,
    ReadinessValuesInput,
    ValuationPayload,
)
from app.modules.lead_magnets.domain.valuation.valuation_data import GrowthBenchmark, ListedComp
from app.modules.lead_magnets.domain.valuation.valuation_methods import (
    ValuationInputs,
    value_company,
)
from app.modules.utilities.domain.json_types import JsonObject

logger = logging.getLogger(__name__)


def readiness_answers(payload: JsonObject) -> ReadinessAnswers:
    parsed = ReadinessPayload.model_validate(payload)
    return ReadinessAnswers(**parsed.answers.model_dump())


@dataclass(frozen=True)
class BenchmarkScore:
    """One benchmark scored once: what the visitor sees, and what the run stores."""

    result: BenchmarkResult
    output: JsonObject


def score_benchmark(payload: JsonObject, dataset: PeerDataset) -> BenchmarkScore:
    """Scores a stored benchmark payload against `dataset`.

    The endpoint calls this once and stores `output` on the run, so the visitor's result, the
    Attio write and the emails all come from the same scoring even if the dataset is edited
    in between.
    """
    parsed = BenchmarkPayload.model_validate(payload)
    # `consent` lives on the stored payload for the write contract's own
    # sake (Attio) but has no place on `BenchmarkInputs` — it isn't a
    # scoring input, same reason `valuation_values()` takes `consent` as
    # a separate keyword rather than off `ValuationInputs`.
    inputs = BenchmarkInputs(**parsed.model_dump(exclude={"consent"}))
    result = evaluate(inputs, dataset)
    return BenchmarkScore(
        result=result,
        output={
            "entry_values": benchmark_values(result, inputs, consent=parsed.consent),
            "score": result.score,
            "band": result.band,
        },
    )


class Pipelines:
    def __init__(self, llm: LeadLLMPort, peer_datasets: PeerDatasetPort) -> None:
        self._llm = llm
        self._peer_datasets = peer_datasets

    async def run(self, tool: str, payload: JsonObject) -> JsonObject:
        if tool == "benchmark":
            return await self._benchmark(payload)
        if tool == "valuation":
            return self._valuation(payload)
        if tool == "readiness":
            return await self._readiness(payload)
        if tool == "buyer_network":
            return await self._buyer_network(payload)
        if tool == "get_started":
            return self._get_started(payload)
        if tool == "insights_report":
            return {}  # a report unlock computes nothing; it only writes the reader to Attio
        if tool == "refer":
            return {}  # a referral is stored and emailed only; no Attio write
        raise NotImplementedError(f"no pipeline for tool {tool!r} yet")

    def fallback(self, tool: str, payload: JsonObject) -> JsonObject | None:
        """`None` means this tool has no fallback and the run is finished for
        good.

        Readiness and benchmark have none: readiness comes only from the
        model, and benchmark uses no model, so a second attempt would only
        repeat the failure. Valuation computes its own figures — the model
        only picks the comparables that set its trading multiples, so with it
        gone the DCF, transaction comps and industry research still produce a
        blended range from static sector data.
        """
        if tool == "valuation":
            return self._valuation(payload)
        return None

    def _get_started(self, payload: JsonObject) -> JsonObject:
        """Pure lead capture: no model call, nothing computed, nothing the
        visitor is shown. The form's own figures go to `seller_role` as-is.

        No `fallback()` branch exists for this tool — see `fallback()`'s own
        docstring above, `None` there is the correct answer for a tool with
        nothing to fall back to, not a sign this path is unreachable. It is
        reachable: `get_started_values` can raise `UnmappedSellTimelineError`
        with no model ever called, and `submit.py::_ensure_ai` catches any
        exception from this method (not only a Bedrock one), consults
        `fallback()`, gets `None`, and finishes the run `"failed"` cleanly.
        """
        return {"entry_values": get_started_values(GetStartedPayload.model_validate(payload))}

    async def _benchmark(self, payload: JsonObject) -> JsonObject:
        return score_benchmark(payload, await self._peer_datasets.load()).output

    def _valuation(self, payload: JsonObject) -> JsonObject:
        """The blended valuation, computed from the submission alone.

        Serves as both the primary path and the fallback: the AI-supplied
        comparables and discount/DCF overrides are applied when the payload
        carries them (from `/analyze` and `/compare`), and omitted when it
        does not. That is what makes a sweeper resume free — no model call,
        and the same figures either way for a given payload.
        """
        parsed = ValuationPayload.model_validate(payload)
        inputs = valuation_inputs(parsed)
        result = value_company(inputs)
        consent = parsed.consent
        return {
            "entry_values": valuation_values(result, inputs, consent=consent),
            "low": result.low,
            "mid": result.mid,
            "high": result.high,
            "methods": [m.name for m in result.methods],
        }

    async def _readiness(self, payload: JsonObject) -> JsonObject:
        parsed = ReadinessPayload.model_validate(payload)
        answers = readiness_answers(payload)
        rules = build_advisory_content(answers)
        revenue_range = parsed.revenue

        # `score` isn't part of the original request — it's the write
        # contract's own bookkeeping, merged in separately by
        # `readiness/endpoints.py` (as `scored.model_dump()`) so this resume
        # never pays for a second scoring call. Deliberately left as a raw
        # lookup rather than a typed field on `ReadinessPayload` itself,
        # then re-hydrated into the real model here.
        stored_score = payload.get("score")
        scored = (
            ReadinessResult.model_validate(stored_score)
            if isinstance(stored_score, dict)
            else await self._llm.score_readiness(
                prompt=readiness_score_prompt(
                    founder=parsed.name,
                    business=parsed.company,
                    sector=parsed.sector,
                    revenue_range=revenue_range or "Not specified",
                    country=parsed.country or "Not specified",
                    answers=answers,
                )
            )
        )

        advisory = rules
        try:
            note = await self._llm.advise_readiness(
                prompt=readiness_advisory_prompt(
                    company=parsed.company,
                    sector=parsed.sector,
                    revenue_range=revenue_range,
                    score=scored.overallScore,
                    band=scored.scoreBand,
                    answers=answers,
                )
            )
            advisory = merge_advisory(rules, note.note)
        except Exception:  # noqa: BLE001 - the note is internal; the score is not
            logger.warning("lead_magnet_advisory_note_failed, keeping the deterministic rules")

        return {
            "entry_values": readiness_values(
                ReadinessValuesInput(
                    score=scored.overallScore,
                    band=scored.scoreBand,
                    advisory=advisory,
                    revenue_usd=revenue_range_midpoint_usd(revenue_range),
                )
            ),
            "score": scored.model_dump(),
            "advisory": asdict(advisory),
        }

    async def _buyer_network(self, payload: JsonObject) -> JsonObject:
        """The application itself is the whole record — unlike readiness,
        there is no score to compute, so there is nothing for a sweeper
        resume to reproduce and no fallback (`fallback()` returns `None` for
        this tool). The qualification note is the one best-effort addition,
        same pattern as readiness's advisory note: it never blocks or fails
        the submission.
        """
        parsed = BuyerNetworkPayload.model_validate(payload)
        check_size_min = parsed.check_size_min
        check_size_max = parsed.check_size_max
        target_geography = parsed.target_geography
        prior_gcc_acquisition = parsed.prior_gcc_acquisition

        note: str | None = None
        try:
            qualification = await self._llm.qualify_buyer(
                prompt=buyer_qualification_prompt(
                    org_name=parsed.org_name,
                    org_type=parsed.org_type,
                    sector_focus=parsed.sector_focus,
                    target_geography=target_geography,
                    check_size_min=check_size_min,
                    check_size_max=check_size_max,
                    prior_gcc_acquisition=prior_gcc_acquisition,
                )
            )
            note = qualification.note
        except Exception:  # noqa: BLE001 - the note is internal; the application is already recorded
            logger.warning("lead_magnet_buyer_qualification_failed, submitting without a note")

        return {
            "entry_values": buyer_values(
                BuyerValuesInput(
                    check_size_min=check_size_min,
                    check_size_max=check_size_max,
                    prior_gcc_acquisition=prior_gcc_acquisition,
                    target_geography=target_geography,
                    qualification_note=note,
                )
            ),
        }


# Each term is scored against every dataset row on the request path; an
# analyst returns a handful, so cap rather than reject (a 422 loses the lead).
_MAX_SEARCH_TERMS = 10
_MAX_SEARCH_TERM_CHARS = 100


def _capped_terms(terms: list[str]) -> tuple[str, ...]:
    return tuple(t[:_MAX_SEARCH_TERM_CHARS] for t in terms[:_MAX_SEARCH_TERMS])


def valuation_inputs(parsed: ValuationPayload) -> ValuationInputs:
    """Rebuilds the valuation inputs from a stored payload.

    Comparables and overrides are read from whatever `/compare` and
    `/analyze` put there. Their absence is the fallback case, not an error.

    Omitted rather than passed as `None` when a discount is genuinely
    absent — `ValuationInputs`' own per-method defaults already apply, and
    staying in sync with those defaults is free this way rather than
    duplicating the numbers here. When present, one AI-judged
    revenue/EBITDA discount pair applies to both trading and transaction
    comps alike (the model gives one opinion, not four).
    """
    comps = [ListedComp(**c.model_dump()) for c in parsed.comps]
    discounts = parsed.discounts

    haircuts: dict[str, float] = {}
    if discounts and discounts.revenue_discount_pct is not None:
        haircuts["trading_haircut_revenue_pct"] = discounts.revenue_discount_pct
        haircuts["transaction_haircut_revenue_pct"] = discounts.revenue_discount_pct
    if discounts and discounts.ebitda_discount_pct is not None:
        haircuts["trading_haircut_ebitda_pct"] = discounts.ebitda_discount_pct
        haircuts["transaction_haircut_ebitda_pct"] = discounts.ebitda_discount_pct

    dcf = parsed.dcf
    growth_override = (
        GrowthBenchmark(
            revenue_growth=dcf.revGrowth,
            ebit_margin_improvement=dcf.ebitMarginImpr,
            depreciation_pct=dcf.daaPct,
            capex_pct=dcf.capexPct,
            working_capital_pct=dcf.nwcPct,
            terminal_growth=dcf.termGrowth,
        )
        if dcf
        else None
    )

    return ValuationInputs(
        revenue=parsed.revenue,
        profit_before_tax=parsed.profit_before_tax,
        owner_salary=parsed.owner_salary,
        sector=parsed.sector,
        geography=parsed.geography,
        stage=parsed.stage,
        cash=parsed.cash,
        debt=parsed.debt,
        ai_comps=tuple(comps),
        growth_override=growth_override,
        transaction_search_terms=_capped_terms(parsed.transaction_search_terms),
        vc_search_terms=_capped_terms(parsed.vc_search_terms),
        **haircuts,
    )
