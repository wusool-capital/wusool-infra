"""engine 0023: seed market.* from the valuation tool's data file (2026-12-05)

The go-live plan's "Valuation data move": the valuation tool's valuation.json seeds the
market tables so the Engine and the MCP tools can read and edit it (AZM-179). Rows:

- transactions -> market.comps + market.comp_sectors (983 of 1,000; 17 listed and left out)
- vc_rounds -> market.vc_rounds (126 of 127; the one whose HQ is "Africa" has no country)
- static_comps -> market.listed_comps (268), its 31 groups -> ref.valuation_groups
- damodaran_wacc, industry_growth -> market.valuation_rules (91 + 32)

The file's 225 sectors join ref.sectors beside the Attio sector-focus codes; a label both
lists share stays one row. Every row is verified and cites its place in the file through
audit.evidence, which the market tables require. The file is pinned by SHA-256, so this
migration loads a frozen copy (alembic/data), so later edits to the tool's file change nothing
here. The tool still reads its own file until the cutover.

Revision ID: a1d4f7c2e905
Revises: f3c6a9e2b418
Create Date: 2026-12-05 00:00:00.000000

"""

import gzip
import hashlib
import json
import logging
import re
import uuid
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import NotRequired, TypedDict, cast

from sqlalchemy import text
from sqlalchemy.engine import Connection

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1d4f7c2e905"
down_revision: str | Sequence[str] | None = "f3c6a9e2b418"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_logger = logging.getLogger("alembic.runtime.migration")

FILE_SHA256 = "af40dfcc5c4c0d50af6891879af6f7ec3592a028537c9aa47c9614fdc9869624"
SOURCE_NAME = "valuation.json"
MILLION = Decimal(1_000_000)
DATASETS = {
    "transactions": "Valuation tool: transactions",
    "vc_rounds": "Valuation tool: VC rounds",
    "listed": "Valuation tool: listed comps",
}
# The VC rounds give some HQs as ISO-3 codes; ref.countries is ISO-2.
ISO3 = {
    "ARE": "AE", "AUT": "AT", "CHE": "CH", "CHN": "CN", "CZE": "CZ", "DEU": "DE",
    "EST": "EE", "FIN": "FI", "FRA": "FR", "GBR": "GB", "IND": "IN", "IRL": "IE",
    "ITA": "IT", "KOR": "KR", "MYS": "MY", "NLD": "NL", "RUS": "RU", "SGP": "SG",
    "SWE": "SE", "TUR": "TR", "USA": "US",
}  # fmt: skip
# Countries the VC rounds name that the Attio country list lacks.
EXTRA_COUNTRIES = (("EE", "Estonia", "europe"),)

type Bind = str | Decimal | date | uuid.UUID | None
type Row = dict[str, Bind]


class _Transaction(TypedDict):
    t: str
    v: str
    h: str
    d: str
    e: NotRequired[float]
    r: NotRequired[float]
    b: NotRequired[float]
    th: NotRequired[str]


class _VcRound(TypedDict):
    c: str
    s: str
    st: str
    h: str
    v: float
    rs: NotRequired[float]
    r24: NotRequired[float]
    r25: NotRequired[float]
    fm: NotRequired[float]
    fw: NotRequired[float]


class _Peer(TypedDict):
    co: str
    tk: str
    ev: float
    rev: float
    ebitda: NotRequired[float]


class _Wacc(TypedDict):
    ke: float
    kd: float


class _Growth(TypedDict):
    revGrowth: float
    ebitMarginImpr: float
    daaPct: float
    capexPct: float
    nwcPct: float
    termGrowth: float


class _ValuationFile(TypedDict):
    """The parts of the valuation tool's file this revision loads."""

    transactions: list[_Transaction]
    vc_rounds: list[_VcRound]
    static_comps: dict[str, list[_Peer]]
    damodaran_wacc: dict[str, _Wacc]
    industry_growth: dict[str, _Growth]
    sectors: list[str]


def _data_file() -> Path:
    # A frozen copy: later edits to the tool's file must not change what this revision loads.
    return Path(__file__).resolve().parent.parent / "data" / "engine_0023_valuation.json.gz"


def _load() -> tuple[bytes, _ValuationFile]:
    body = gzip.decompress(_data_file().read_bytes())
    digest = hashlib.sha256(body).hexdigest()
    if digest != FILE_SHA256:
        raise RuntimeError(f"the frozen valuation.json copy is corrupt (sha256 {digest})")
    return body, cast(_ValuationFile, json.loads(body))


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def _tags(value: str) -> list[str]:
    return [t.strip() for t in value.split(",") if t.strip()]


def _usd(millions: float | None) -> Decimal | None:
    return None if millions is None else Decimal(str(millions)) * MILLION


def _dec(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _sector_labels(data: _ValuationFile) -> list[str]:
    return sorted(set(data["sectors"]) | {r["s"] for r in data["vc_rounds"]})


def _group_keys(data: _ValuationFile) -> list[str]:
    return sorted(set(data["static_comps"]) | set(data["industry_growth"]))


def _code_map(existing: dict[str, str], labels: Iterable[str]) -> dict[str, str]:
    """Label -> code; a label already in `existing` keeps its code, a new one is slugged."""
    taken = set(existing.values())
    codes: dict[str, str] = {}
    for label in labels:
        if label in existing:
            codes[label] = existing[label]
            continue
        code = _slug(label)
        while code in taken:
            code += "_v"
        taken.add(code)
        codes[label] = code
    return codes


def _pairs(conn: Connection, sql: str) -> list[tuple[str, str]]:
    return [(str(a), str(b)) for a, b in conn.execute(text(sql))]


def _evidence(raw_input_id: uuid.UUID, locator: str) -> Row:
    return {"id": uuid.uuid4(), "raw": raw_input_id, "locator": locator}


def upgrade() -> None:
    """Upgrade schema."""
    body, data = _load()
    conn = op.get_bind()
    conn.execute(text("SET ROLE wusool_owner"))

    conn.execute(
        text(
            "INSERT INTO ref.countries (code, name, region_code) VALUES (:c, :n, :r) "
            "ON CONFLICT DO NOTHING"
        ),
        [{"c": c, "n": n, "r": r} for c, n, r in EXTRA_COUNTRIES],
    )
    country_by_name = {
        name: code for code, name in _pairs(conn, "SELECT code, name FROM ref.countries")
    }

    existing = {label: code for code, label in _pairs(conn, "SELECT code, label FROM ref.sectors")}
    sector = _code_map(existing, _sector_labels(data))
    conn.execute(
        text("INSERT INTO ref.sectors (code, label) VALUES (:c, :l) ON CONFLICT DO NOTHING"),
        [{"c": code, "l": label} for label, code in sector.items() if label not in existing],
    )
    # The file keys EdTech and Edtech apart (the plan counts 33 groups), so both stay.
    group = _code_map({}, _group_keys(data))
    conn.execute(
        text(
            "INSERT INTO ref.valuation_groups (code, label) VALUES (:c, :l) ON CONFLICT DO NOTHING"
        ),
        [{"c": code, "l": key} for key, code in group.items()],
    )

    conn.execute(
        text(
            "INSERT INTO audit.raw_inputs (source, external_id, content_type, body, sha256) "
            "VALUES ('upload', :ext, 'application/json', :body, :sha) ON CONFLICT DO NOTHING"
        ),
        {"ext": f"valuation.json:{FILE_SHA256}", "body": body, "sha": FILE_SHA256},
    )
    # raw_inputs is append-only, so a rerun after a downgrade reuses the stored file.
    raw_input_id = conn.execute(
        text("SELECT id FROM audit.raw_inputs WHERE source = 'upload' AND external_id = :ext"),
        {"ext": f"valuation.json:{FILE_SHA256}"},
    ).scalar_one()
    dataset: dict[str, uuid.UUID] = {}
    for key, name in DATASETS.items():
        dataset[key] = conn.execute(
            text(
                "INSERT INTO market.comp_datasets (name, publisher) "
                "VALUES (:n, 'Wusool valuation tool') RETURNING id"
            ),
            {"n": name},
        ).scalar_one()

    evidence: list[Row] = []
    comps: list[Row] = []
    comp_sectors: list[Row] = []
    seen: set[tuple[str, str, Decimal]] = set()
    for index, row in enumerate(data["transactions"]):
        tags = list(dict.fromkeys(t for t in _tags(row["v"]) if t in sector))
        ev = _usd(row.get("e"))
        key = (row["t"].lower(), row["d"], ev or Decimal(0))
        reason = (
            "no_known_sector" if not tags
            else "no_multiple" if row.get("r") is None and row.get("b") is None
            else "duplicate" if key in seen
            else None
        )  # fmt: skip
        if reason is not None:
            _logger.info(
                "valuation seed: transaction %d (%s) left out: %s", index, row["t"], reason
            )
            continue
        seen.add(key)
        proof = _evidence(raw_input_id, f"$.transactions[{index}]")
        evidence.append(proof)
        comp_id = uuid.uuid4()
        comps.append(
            {
                "id": comp_id, "dataset": dataset["transactions"], "target": row["t"],
                "sector": sector[tags[0]], "country": country_by_name[row["h"]],
                "deal_on": date.fromisoformat(row["d"]), "theme": row.get("th"), "ev": ev,
                "ev_ebitda": _dec(row.get("b")), "ev_revenue": _dec(row.get("r")),
                "evidence": proof["id"],
            }
        )  # fmt: skip
        comp_sectors += [{"comp": comp_id, "sector": sector[t]} for t in tags]

    rounds: list[Row] = []
    for index, row in enumerate(data["vc_rounds"]):
        country = ISO3.get(row["h"]) or country_by_name.get(row["h"])
        if country is None:
            _logger.info("valuation seed: VC round %d (%s) left out: no country", index, row["c"])
            continue
        proof = _evidence(raw_input_id, f"$.vc_rounds[{index}]")
        evidence.append(proof)
        rounds.append(
            {
                "dataset": dataset["vc_rounds"], "company": row["c"], "sector": sector[row["s"]],
                "stage": row["st"], "country": country, "valuation": _dec(row["v"]),
                "raised": _dec(row.get("rs")), "fy": _dec(row.get("r24")),
                "forward": _dec(row.get("r25")), "fy_x": _dec(row.get("fm")),
                "forward_x": _dec(row.get("fw")), "evidence": proof["id"],
            }
        )  # fmt: skip

    listed: list[Row] = []
    for key, peers in data["static_comps"].items():
        for index, row in enumerate(peers):
            proof = _evidence(raw_input_id, f"$.static_comps[{json.dumps(key)}][{index}]")
            evidence.append(proof)
            listed.append(
                {
                    "dataset": dataset["listed"], "group": group[key], "company": row["co"],
                    "ticker": row["tk"], "ev": _usd(row["ev"]), "revenue": _usd(row["rev"]),
                    "ebitda": _usd(row.get("ebitda")), "evidence": proof["id"],
                }
            )  # fmt: skip

    rules: list[Row] = []
    for industry, row in data["damodaran_wacc"].items():
        proof = _evidence(raw_input_id, f"$.damodaran_wacc[{json.dumps(industry)}]")
        evidence.append(proof)
        rules.append(
            {"kind": "wacc", "industry": industry, "group": None,
             "ke": _dec(row["ke"]), "kd": _dec(row["kd"]), "growth": None, "margin": None,
             "dep": None, "capex": None, "wc": None, "terminal": None, "evidence": proof["id"]}
        )  # fmt: skip
    for key, row in data["industry_growth"].items():
        proof = _evidence(raw_input_id, f"$.industry_growth[{json.dumps(key)}]")
        evidence.append(proof)
        rules.append(
            {"kind": "growth", "industry": None, "group": group[key], "ke": None, "kd": None,
             "growth": _dec(row["revGrowth"]), "margin": _dec(row["ebitMarginImpr"]),
             "dep": _dec(row["daaPct"]), "capex": _dec(row["capexPct"]),
             "wc": _dec(row["nwcPct"]), "terminal": _dec(row["termGrowth"]),
             "evidence": proof["id"]}
        )  # fmt: skip

    conn.execute(
        text(
            "INSERT INTO audit.evidence (id, raw_input_id, locator_kind, locator, captured_at, "
            "cited_by) VALUES (:id, :raw, 'json_path', :locator, now(), 'system')"
        ),
        evidence,
    )
    # is_verified is generated from verified_at; no verifier is named for the seed.
    verified = f"'{SOURCE_NAME}', now()"
    conn.execute(
        text(
            "INSERT INTO market.comps (id, dataset_id, target_name, sector_code, country_code, "
            "deal_on, theme, enterprise_value_usd, ev_ebitda, ev_revenue, evidence_id, "
            "source_name, verified_at) VALUES (:id, :dataset, :target, :sector, "
            f":country, :deal_on, :theme, :ev, :ev_ebitda, :ev_revenue, :evidence, "
            f"{verified})"
        ),
        comps,
    )
    conn.execute(
        text(
            "INSERT INTO market.comp_sectors (comp_id, sector_code) VALUES (:comp, :sector) "
            "ON CONFLICT DO NOTHING"
        ),
        comp_sectors,
    )
    conn.execute(
        text(
            "INSERT INTO market.vc_rounds (dataset_id, company_name, sector_code, stage, "
            "country_code, valuation_usd, raised_usd, revenue_fy_usd, revenue_forward_usd, "
            "fy_multiple, forward_multiple, evidence_id, source_name, verified_at) "
            "VALUES (:dataset, :company, :sector, :stage, :country, :valuation, :raised, :fy, "
            f":forward, :fy_x, :forward_x, :evidence, {verified})"
        ),
        rounds,
    )
    conn.execute(
        text(
            "INSERT INTO market.listed_comps (dataset_id, group_code, company_name, ticker, "
            "enterprise_value_usd, revenue_usd, ebitda_usd, evidence_id, source_name, "
            "verified_at) VALUES (:dataset, :group, :company, :ticker, :ev, "
            f":revenue, :ebitda, :evidence, {verified})"
        ),
        listed,
    )
    conn.execute(
        text(
            "INSERT INTO market.valuation_rules (kind, industry, group_code, cost_of_equity_pct, "
            "cost_of_debt_pct, revenue_growth_pct, ebit_margin_improvement_pct, "
            "depreciation_pct, capex_pct, working_capital_pct, terminal_growth_pct, "
            "evidence_id, source_name, verified_at) VALUES (:kind, :industry, "
            ":group, :ke, :kd, :growth, :margin, :dep, :capex, :wc, :terminal, :evidence, "
            f"{verified})"
        ),
        rules,
    )
    _logger.info(
        "valuation seed: %d comps, %d VC rounds, %d listed comps, %d rules",
        len(comps), len(rounds), len(listed), len(rules),
    )  # fmt: skip
    conn.execute(text("RESET ROLE"))


def downgrade() -> None:
    """Downgrade schema: removes what upgrade added, except the append-only file and evidence."""
    _, data = _load()
    conn = op.get_bind()
    conn.execute(text("SET ROLE wusool_owner"))
    names = list(DATASETS.values())
    for table in ("comps", "vc_rounds", "listed_comps"):
        conn.execute(
            text(
                f"DELETE FROM market.{table} WHERE dataset_id IN "  # noqa: S608
                "(SELECT id FROM market.comp_datasets WHERE name = ANY(:names))"
            ),
            {"names": names},
        )
    conn.execute(
        text("DELETE FROM market.valuation_rules WHERE source_name = :s"), {"s": SOURCE_NAME}
    )
    conn.execute(
        text("DELETE FROM market.comp_datasets WHERE name = ANY(:names)"), {"names": names}
    )
    conn.execute(
        text("DELETE FROM ref.valuation_groups WHERE code = ANY(:codes)"),
        {"codes": list(_code_map({}, _group_keys(data)).values())},
    )
    # Only the sectors this revision added: the Attio sector codes keep their rows.
    conn.execute(
        text(
            "DELETE FROM ref.sectors WHERE label = ANY(:labels) AND code NOT IN "
            "(SELECT ref_code FROM ref.attio_option_map "
            "WHERE attio_attribute IN ('sector_focus', 'target_vertical', 'sector'))"
        ),
        {"labels": _sector_labels(data)},
    )
    conn.execute(
        text("DELETE FROM ref.countries WHERE code = ANY(:codes) AND attio_option_title IS NULL"),
        {"codes": [c for c, _, _ in EXTRA_COUNTRIES]},
    )
    conn.execute(text("RESET ROLE"))
