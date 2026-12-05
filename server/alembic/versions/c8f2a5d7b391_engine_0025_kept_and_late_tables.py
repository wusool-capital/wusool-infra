"""engine 0025: homes for the kept tables and the late tables (2026-12-05)

The go-live plan's "What happens to today's tables" keeps tool_runs, command_runs, the
matching, discovery and enrichment tables, and feedback_submissions, moved into their
module's schema and re-keyed to core. Its late-table list adds audit.attio_sent_values,
audit.auto_create_keys, comms.interaction_review_items and comms.meetings.user_notes.
None of them existed. This revision builds them empty: the AZM-184 backfill copies the
rows, and each module switches to its table at its own cutover.

Re-keying: an Attio id that pointed at a mirror row becomes the core uuid. A Slack user
id becomes a core.users reference, with the Slack id kept beside it, because core.users
holds no Slack ids yet. Tables that only guard Attio writes keep their Attio ids.

Revision ID: c8f2a5d7b391
Revises: b6e9d3a1f472
Create Date: 2026-12-05 00:00:00.000000

"""

from collections.abc import Sequence

from sqlalchemy.util import await_only

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8f2a5d7b391"
down_revision: str | Sequence[str] | None = "b6e9d3a1f472"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "intake.tool_runs",
    "audit.command_runs",
    "intake.match_scores",
    "intake.match_results",
    "intake.discovery_reviews",
    "intake.linkedin_scans",
    "intake.signals",
    "comms.feedback_submissions",
    "audit.attio_sent_values",
    "audit.auto_create_keys",
    "comms.interaction_review_items",
)


def _run_script(sql: str) -> None:
    """Run a multi-statement script inside Alembic's transaction (asyncpg simple protocol)."""
    op.execute("SELECT 1")
    driver = op.get_bind().connection.driver_connection
    if driver is None:
        raise RuntimeError("no database connection")
    await_only(driver.execute(sql))


UPGRADE_SQL = r"""
SET ROLE wusool_owner;

-- The lead tools' run ledger; events link to it through ledger_kind / ledger_id.
CREATE TABLE intake.tool_runs (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  tool text NOT NULL,
  status text NOT NULL CHECK (status IN ('running','succeeded','failed','abandoned')),
  idempotency_key text,
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  attempt_count integer NOT NULL DEFAULT 1 CHECK (attempt_count >= 1),
  error text,
  payload jsonb NOT NULL DEFAULT '{}',
  organization_id uuid REFERENCES core.organizations ON DELETE SET NULL,
  person_id uuid REFERENCES core.people ON DELETE SET NULL,
  seller_role_id uuid REFERENCES core.seller_roles ON DELETE SET NULL,
  buyer_role_id uuid REFERENCES core.buyer_roles ON DELETE SET NULL,
  buyer_role_ids uuid[] NOT NULL DEFAULT '{}',      -- was buyer_role_entry_ids (Attio entry ids)
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_tool_runs_tool_time ON intake.tool_runs (tool, started_at DESC);
CREATE INDEX ix_tool_runs_org ON intake.tool_runs (organization_id);
CREATE INDEX ix_tool_runs_person ON intake.tool_runs (person_id);
CREATE INDEX ix_tool_runs_seller ON intake.tool_runs (seller_role_id);
CREATE INDEX ix_tool_runs_buyer ON intake.tool_runs (buyer_role_id);

-- The Slack command ledger, which also takes MCP and Engine runs.
CREATE TABLE audit.command_runs (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  command text NOT NULL CHECK (command IN ('add_seller','add_buyer','edit_seller','edit_buyer')),
  invoked_via text NOT NULL CHECK (invoked_via IN ('slack','discovery','mcp','engine')),
  requested_by uuid REFERENCES core.users ON DELETE SET NULL,
  requested_by_slack_id text,
  status text NOT NULL CHECK (status IN ('running','succeeded','failed','partial')),
  organization_id uuid REFERENCES core.organizations ON DELETE SET NULL,
  seller_role_id uuid REFERENCES core.seller_roles ON DELETE SET NULL,
  buyer_role_id uuid REFERENCES core.buyer_roles ON DELETE SET NULL,
  landed text[] NOT NULL DEFAULT '{}',
  changed_fields text[] NOT NULL DEFAULT '{}',
  error text,
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_command_runs_time ON audit.command_runs (started_at DESC);
CREATE INDEX ix_command_runs_requester ON audit.command_runs (requested_by);
CREATE INDEX ix_command_runs_org ON audit.command_runs (organization_id);
CREATE INDEX ix_command_runs_seller ON audit.command_runs (seller_role_id);
CREATE INDEX ix_command_runs_buyer ON audit.command_runs (buyer_role_id);

CREATE TABLE intake.match_scores (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  buyer_organization_id uuid NOT NULL REFERENCES core.organizations ON DELETE CASCADE,
  seller_organization_id uuid NOT NULL REFERENCES core.organizations ON DELETE CASCADE,
  score numeric NOT NULL,
  dims jsonb NOT NULL DEFAULT '{}',
  reasoning text,
  citations jsonb NOT NULL DEFAULT '[]',
  generated_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_match_scores_pair ON intake.match_scores (buyer_organization_id, seller_organization_id);
CREATE INDEX ix_match_scores_seller ON intake.match_scores (seller_organization_id);

-- One row per buyer in a matching run; intake.search_runs.match_run_id names the run.
CREATE TABLE intake.match_results (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  run_id uuid NOT NULL,
  buyer_organization_id uuid NOT NULL REFERENCES core.organizations ON DELETE CASCADE,
  buyer_role_id uuid NOT NULL REFERENCES core.buyer_roles ON DELETE CASCADE,
  rank integer,
  seller_organization_id uuid REFERENCES core.organizations ON DELETE CASCADE,
  seller_role_id uuid REFERENCES core.seller_roles ON DELETE CASCADE,
  mandate_id uuid REFERENCES core.mandates ON DELETE SET NULL,     -- was deal_attio_id
  match_score_id uuid REFERENCES intake.match_scores ON DELETE SET NULL,
  match_score numeric,
  data_confidence numeric,
  why_chosen_over_alternatives text,
  recommended_pitch text,
  risks_and_gaps text,
  status text NOT NULL DEFAULT 'GENERATED'
    CHECK (status IN ('GENERATED','PENDING_REVIEW','APPROVED','REJECTED','FAILED')),
  approved_by uuid REFERENCES core.users ON DELETE SET NULL,
  approved_by_slack_id text,
  decision text CHECK (decision IN ('APPROVED','REJECTED')),
  decided_at timestamptz,
  decision_notes text,
  requested_by uuid REFERENCES core.users ON DELETE SET NULL,
  requested_by_slack_id text,
  model_version text,
  requirement_profile_version integer,
  requirement_profile jsonb,
  candidates_considered integer,
  candidates_filtered integer,
  filters_skipped jsonb NOT NULL DEFAULT '[]',
  vector_queries jsonb,
  final_candidate_ids jsonb,
  execution_duration_ms integer,
  errors jsonb,
  started_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz,
  metadata jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_match_results_run ON intake.match_results (run_id);
CREATE INDEX ix_match_results_buyer_org ON intake.match_results (buyer_organization_id);
CREATE INDEX ix_match_results_buyer_role ON intake.match_results (buyer_role_id);
CREATE INDEX ix_match_results_seller_org ON intake.match_results (seller_organization_id);
CREATE INDEX ix_match_results_seller_role ON intake.match_results (seller_role_id);
CREATE INDEX ix_match_results_mandate ON intake.match_results (mandate_id);
CREATE INDEX ix_match_results_score ON intake.match_results (match_score_id);
CREATE INDEX ix_match_results_approver ON intake.match_results (approved_by);
CREATE INDEX ix_match_results_requester ON intake.match_results (requested_by);

-- Google Places finds held for review; keyed on the place id, linked once in core.
CREATE TABLE intake.discovery_reviews (
  place_id text PRIMARY KEY,
  organization_id uuid REFERENCES core.organizations ON DELETE SET NULL,
  org_name text NOT NULL,
  draft jsonb NOT NULL,
  flagged_at timestamptz NOT NULL DEFAULT now(),
  posted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_discovery_reviews_org ON intake.discovery_reviews (organization_id);

-- The kept enrichment tables carry evidence_id NOT NULL, as the plan's DDL requires.
CREATE TABLE intake.linkedin_scans (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  organization_id uuid NOT NULL REFERENCES core.organizations ON DELETE CASCADE,
  seller_role_id uuid REFERENCES core.seller_roles ON DELETE SET NULL,
  buyer_role_id uuid REFERENCES core.buyer_roles ON DELETE SET NULL,
  requested_by uuid REFERENCES core.users ON DELETE SET NULL,
  requested_by_slack_id text,
  status text NOT NULL CHECK (status IN ('succeeded','failed')),
  error text,
  posts_found integer NOT NULL DEFAULT 0 CHECK (posts_found >= 0),
  job_changes_found integer NOT NULL DEFAULT 0 CHECK (job_changes_found >= 0),
  contacts_scanned integer NOT NULL DEFAULT 0 CHECK (contacts_scanned >= 0),
  contacts_without_linkedin integer NOT NULL DEFAULT 0 CHECK (contacts_without_linkedin >= 0),
  started_at timestamptz NOT NULL,
  finished_at timestamptz NOT NULL,
  evidence_id uuid NOT NULL REFERENCES audit.evidence ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_linkedin_scans_org ON intake.linkedin_scans (organization_id);
CREATE INDEX ix_linkedin_scans_seller ON intake.linkedin_scans (seller_role_id);
CREATE INDEX ix_linkedin_scans_buyer ON intake.linkedin_scans (buyer_role_id);
CREATE INDEX ix_linkedin_scans_requester ON intake.linkedin_scans (requested_by);
CREATE INDEX ix_linkedin_scans_evidence ON intake.linkedin_scans (evidence_id);

CREATE TABLE intake.signals (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  organization_id uuid NOT NULL REFERENCES core.organizations ON DELETE CASCADE,
  source text NOT NULL CHECK (source IN ('transcript','news','linkedin','jobs')),
  payload jsonb NOT NULL DEFAULT '{}',
  ts timestamptz NOT NULL DEFAULT now(),
  rank integer,
  source_cite text,
  external_id text,
  tool_run_id uuid REFERENCES intake.tool_runs ON DELETE SET NULL,
  meeting_id uuid REFERENCES comms.meetings ON DELETE SET NULL,
  linkedin_scan_id uuid REFERENCES intake.linkedin_scans ON DELETE SET NULL,
  evidence_id uuid NOT NULL REFERENCES audit.evidence ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_signals_org_time ON intake.signals (organization_id, ts DESC);
CREATE INDEX ix_signals_tool_run ON intake.signals (tool_run_id);
CREATE INDEX ix_signals_meeting ON intake.signals (meeting_id);
CREATE INDEX ix_signals_scan ON intake.signals (linkedin_scan_id);
CREATE INDEX ix_signals_evidence ON intake.signals (evidence_id);

-- Scribe's in-app feedback.
CREATE TABLE comms.feedback_submissions (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  category text NOT NULL
    CHECK (category IN ('bug','feature_request','transcription_quality','other')),
  message text NOT NULL,
  contact text,
  install_id text NOT NULL,
  app_version text NOT NULL,
  platform text NOT NULL,
  email_sent boolean NOT NULL DEFAULT false,
  email_sent_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_feedback_submissions_time ON comms.feedback_submissions (created_at DESC);

-- Guards for writes to Attio; kept until Attio retires, so they keep Attio ids.
CREATE TABLE audit.attio_sent_values (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  object text NOT NULL CHECK (object IN ('organizations','person','deal')),
  record_attio_id text NOT NULL,
  field text NOT NULL,
  value text,
  baseline text,                                    -- the field's value when it was seeded
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (object, record_attio_id, field));
CREATE TABLE audit.auto_create_keys (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  kind text NOT NULL CHECK (kind IN ('person','organization')),
  key text NOT NULL,
  record_attio_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (kind, key));

-- Shared domains and emails held for review; stays after Attio retires.
CREATE TABLE comms.interaction_review_items (
  id uuid PRIMARY KEY DEFAULT uuidv7(),
  kind text NOT NULL CHECK (kind IN ('shared_domain','shared_email')),
  value text NOT NULL,
  subject text,
  record_attio_ids text[] NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','dismissed')),
  notified_at timestamptz,                          -- when the daily post first listed it
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_interaction_review_items_open ON comms.interaction_review_items (kind, value)
  WHERE status = 'open';

-- Scribe's advisor notes, editable after a push.
ALTER TABLE comms.meetings ADD COLUMN user_notes text;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['intake.tool_runs','audit.command_runs','intake.match_scores',
    'intake.match_results','intake.discovery_reviews','intake.linkedin_scans','intake.signals',
    'comms.feedback_submissions','audit.attio_sent_values','audit.auto_create_keys',
    'comms.interaction_review_items'] LOOP
    EXECUTE format('CREATE TRIGGER trg_%s_updated_at BEFORE UPDATE ON %s '
                   'FOR EACH ROW EXECUTE FUNCTION util.set_updated_at()', split_part(t, '.', 2), t);
  END LOOP;
END $$;

RESET ROLE;
"""

DOWNGRADE_SQL = r"""
SET ROLE wusool_owner;
ALTER TABLE comms.meetings DROP COLUMN user_notes;
DROP TABLE comms.interaction_review_items, audit.auto_create_keys, audit.attio_sent_values,
  comms.feedback_submissions, intake.signals, intake.linkedin_scans, intake.discovery_reviews,
  intake.match_results, intake.match_scores, audit.command_runs, intake.tool_runs;
RESET ROLE;
"""


def upgrade() -> None:
    """Upgrade schema."""
    _run_script(UPGRADE_SQL)


def downgrade() -> None:
    """Downgrade schema."""
    _run_script(DOWNGRADE_SQL)
