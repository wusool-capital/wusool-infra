"""engine 0024: the GCC SME Benchmark's data moves to market (2026-12-05)

benchmark_peer_cuts and benchmark_rules reached the old database after the DDL was
written; the go-live plan's proposed home is market.benchmark_peer_cuts and
market.benchmark_rules. This revision builds them with the same columns and checks,
and copies every row, keeping its id.

Editors were Slack user ids. They map to core.users where a user carries that Slack id,
and the original id and name are kept, so nothing is lost. The benchmark module still
reads and writes the public tables until its cutover.

Revision ID: b6e9d3a1f472
Revises: a1d4f7c2e905
Create Date: 2026-12-05 00:00:00.000000

"""

from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.util import await_only

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b6e9d3a1f472"
down_revision: str | Sequence[str] | None = "a1d4f7c2e905"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _run_script(sql: str) -> None:
    """Run a multi-statement script inside Alembic's transaction (asyncpg simple protocol)."""
    op.execute("SELECT 1")
    driver = op.get_bind().connection.driver_connection
    if driver is None:
        raise RuntimeError("no database connection")
    await_only(driver.execute(sql))


UPGRADE_SQL = r"""
SET ROLE wusool_owner;

CREATE TABLE market.benchmark_peer_cuts (            -- one row per sector (sme) or stage (tech)
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  mode text NOT NULL CHECK (mode IN ('sme','tech')),
  key text NOT NULL,
  label text NOT NULL,
  sample_size integer CHECK (sample_size >= 0),
  multi_site boolean NOT NULL DEFAULT false,
  b2b boolean NOT NULL DEFAULT false,
  anchors jsonb NOT NULL,                            -- {metric: [p10, p25, p50, p75, p90]}
  created_by uuid REFERENCES core.users ON DELETE SET NULL,
  created_by_slack_id text,
  updated_by uuid REFERENCES core.users ON DELETE SET NULL,
  updated_by_slack_id text,
  updated_by_name text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (mode, key));
CREATE INDEX ix_benchmark_peer_cuts_creator ON market.benchmark_peer_cuts (created_by);
CREATE INDEX ix_benchmark_peer_cuts_updater ON market.benchmark_peer_cuts (updated_by);

CREATE TABLE market.benchmark_rules (                -- revenue bands and metric weights
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  kind text NOT NULL CHECK (kind IN ('band','metric')),
  mode text CHECK (mode IS NULL OR mode IN ('sme','tech')),
  code text NOT NULL,
  position smallint NOT NULL,
  label text NOT NULL,
  max_usd numeric,                                   -- NULL on the open-ended top band
  ebitda_adj numeric,
  rev_emp_mult numeric,
  rent_mult numeric,
  unit text,
  higher_is_better boolean,
  weight integer CHECK (weight IS NULL OR weight >= 0),
  observed boolean,                                  -- tech metrics only
  created_by uuid REFERENCES core.users ON DELETE SET NULL,
  created_by_slack_id text,
  updated_by uuid REFERENCES core.users ON DELETE SET NULL,
  updated_by_slack_id text,
  updated_by_name text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((kind = 'band' AND mode IS NULL AND ebitda_adj IS NOT NULL AND rev_emp_mult IS NOT NULL
          AND rent_mult IS NOT NULL AND unit IS NULL AND higher_is_better IS NULL
          AND weight IS NULL AND observed IS NULL)
      OR (kind = 'metric' AND mode IS NOT NULL AND unit IS NOT NULL
          AND higher_is_better IS NOT NULL AND weight IS NOT NULL AND max_usd IS NULL
          AND ebitda_adj IS NULL AND rev_emp_mult IS NULL AND rent_mult IS NULL)));
CREATE UNIQUE INDEX uq_benchmark_rules_band ON market.benchmark_rules (code) WHERE kind = 'band';
CREATE UNIQUE INDEX uq_benchmark_rules_metric ON market.benchmark_rules (mode, code)
  WHERE kind = 'metric';
CREATE INDEX ix_benchmark_rules_creator ON market.benchmark_rules (created_by);
CREATE INDEX ix_benchmark_rules_updater ON market.benchmark_rules (updated_by);

-- The same triggers as every market record table: updated_at, and field history.
CREATE TRIGGER trg_benchmark_peer_cuts_updated_at BEFORE UPDATE ON market.benchmark_peer_cuts
  FOR EACH ROW EXECUTE FUNCTION util.set_updated_at();
CREATE TRIGGER trg_benchmark_peer_cuts_changes AFTER UPDATE ON market.benchmark_peer_cuts
  FOR EACH ROW EXECUTE FUNCTION audit.capture_changes();
CREATE TRIGGER trg_benchmark_rules_updated_at BEFORE UPDATE ON market.benchmark_rules
  FOR EACH ROW EXECUTE FUNCTION util.set_updated_at();
CREATE TRIGGER trg_benchmark_rules_changes AFTER UPDATE ON market.benchmark_rules
  FOR EACH ROW EXECUTE FUNCTION audit.capture_changes();

-- The public tables belong to the migration user, so the copy runs as that user.
RESET ROLE;

INSERT INTO market.benchmark_peer_cuts (id, mode, key, label, sample_size, multi_site, b2b,
  anchors, created_by, created_by_slack_id, updated_by, updated_by_slack_id, updated_by_name,
  created_at, updated_at)
SELECT p.id, p.mode, p.key, p.label, p.sample_size, p.multi_site, p.b2b, p.anchors,
  c.id, p.created_by, u.id, p.updated_by, p.updated_by_name, p.created_at, p.updated_at
FROM public.benchmark_peer_cuts p
LEFT JOIN core.users c ON c.slack_user_id = p.created_by
LEFT JOIN core.users u ON u.slack_user_id = p.updated_by;

INSERT INTO market.benchmark_rules (id, kind, mode, code, position, label, max_usd, ebitda_adj,
  rev_emp_mult, rent_mult, unit, higher_is_better, weight, observed, created_by,
  created_by_slack_id, updated_by, updated_by_slack_id, updated_by_name, created_at, updated_at)
SELECT r.id, r.kind, r.mode, r.code, r.position, r.label, r.max_usd, r.ebitda_adj,
  r.rev_emp_mult, r.rent_mult, r.unit, r.higher_is_better, r.weight, r.observed, c.id,
  r.created_by, u.id, r.updated_by, r.updated_by_name, r.created_at, r.updated_at
FROM public.benchmark_rules r
LEFT JOIN core.users c ON c.slack_user_id = r.created_by
LEFT JOIN core.users u ON u.slack_user_id = r.updated_by;
"""

DOWNGRADE_SQL = r"""
SET ROLE wusool_owner;
DROP TABLE market.benchmark_rules;
DROP TABLE market.benchmark_peer_cuts;
RESET ROLE;
"""


def upgrade() -> None:
    """Upgrade schema."""
    _run_script(UPGRADE_SQL)
    counts = (
        op.get_bind()
        .execute(
            text(
                "SELECT (SELECT count(*) FROM market.benchmark_peer_cuts), "
                "(SELECT count(*) FROM public.benchmark_peer_cuts), "
                "(SELECT count(*) FROM market.benchmark_rules), "
                "(SELECT count(*) FROM public.benchmark_rules)"
            )
        )
        .one()
    )
    if counts[0] != counts[1] or counts[2] != counts[3]:
        raise RuntimeError(f"benchmark copy is short: {tuple(counts)}")


def downgrade() -> None:
    """Downgrade schema."""
    _run_script(DOWNGRADE_SQL)
