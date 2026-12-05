"""The backfill's plain table copies: public tables the dual write does not cover.

Each copy is one `INSERT ... SELECT` that re-keys Attio ids to core uuids and Slack ids
to `core.users` (keeping the Slack id), and keeps the public row's id or a fixed key, so
a rerun inserts nothing. A `skipped` query lists every row the copy cannot place, with
its reason, before the insert runs. None of these tables carries the audit trigger.
"""

from dataclasses import dataclass

# Re-keying fragments: a public reference resolved to its core row, or NULL.
_ORG = "(SELECT id FROM core.organizations WHERE attio_record_id = {0})"
_PERSON = "(SELECT id FROM core.people WHERE attio_record_id = {0})"
_MANDATE = "(SELECT id FROM core.mandates WHERE attio_record_id = {0})"
_SLACK_USER = "(SELECT id FROM core.users WHERE slack_user_id = {0})"
_SELLER = (
    "(SELECT c.id FROM public.seller_roles p JOIN core.seller_roles c "
    "ON c.attio_entry_id = p.legacy_entry_id WHERE p.id = {0})"
)
_BUYER = (
    "(SELECT c.id FROM public.buyer_roles p JOIN core.buyer_roles c "
    "ON c.attio_entry_id = p.legacy_entry_id WHERE p.id = {0})"
)


def _counted(insert: str) -> str:
    """Wraps an INSERT so the copy reports how many rows it added."""
    return f"WITH ins AS ({insert} RETURNING 1) SELECT count(*) FROM ins"


@dataclass(frozen=True, kw_only=True)
class CopySpec:
    """One public table's copy: what it cannot place, then the statements that move it."""

    name: str
    skipped: str | None
    statements: tuple[str, ...]


TOOL_RUNS = CopySpec(
    name="tool_runs",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO intake.tool_runs (id, tool, status, idempotency_key, started_at, "
            "finished_at, attempt_count, error, payload, organization_id, person_id, "
            "seller_role_id, buyer_role_id, buyer_role_ids, created_at) "
            "SELECT t.id, t.tool, t.status, t.idempotency_key, t.started_at, t.finished_at, "
            "t.attempt_count, t.error, t.payload, "
            f"{_ORG.format('t.organization_attio_id')}, {_PERSON.format('t.person_attio_id')}, "
            f"{_SELLER.format('t.seller_role_id')}, {_BUYER.format('t.buyer_role_id')}, "
            "COALESCE((SELECT array_agg(c.id) FROM core.buyer_roles c "
            "WHERE c.attio_entry_id = ANY (t.buyer_role_entry_ids)), '{}'), t.created_at "
            "FROM public.tool_runs t ON CONFLICT (id) DO NOTHING"
        ),
    ),
)

COMMAND_RUNS = CopySpec(
    name="command_runs",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.command_runs (id, command, invoked_via, requested_by, "
            "requested_by_slack_id, status, organization_id, seller_role_id, buyer_role_id, "
            "landed, changed_fields, error, started_at, finished_at, created_at) "
            "SELECT r.id, r.command, r.invoked_via, "
            f"{_SLACK_USER.format('r.requested_by')}, r.requested_by, r.status, "
            f"{_ORG.format('r.org_attio_id')}, {_SELLER.format('r.seller_role_id')}, "
            f"{_BUYER.format('r.buyer_role_id')}, r.landed, r.changed_fields, r.error, "
            "r.started_at, r.finished_at, r.created_at "
            "FROM public.command_runs r ON CONFLICT (id) DO NOTHING"
        ),
    ),
)

MATCH_SCORES = CopySpec(
    name="match_scores",
    skipped=(
        "SELECT s.id::text, 'parent_missing:organization' FROM public.match_scores s "
        f"WHERE {_ORG.format('s.buyer_attio_id')} IS NULL "
        f"OR {_ORG.format('s.seller_attio_id')} IS NULL"
    ),
    statements=(
        _counted(
            "INSERT INTO intake.match_scores (id, buyer_organization_id, "
            "seller_organization_id, score, dims, reasoning, citations, generated_at, "
            "created_at) "
            f"SELECT s.id, {_ORG.format('s.buyer_attio_id')}, "
            f"{_ORG.format('s.seller_attio_id')}, s.score, s.dims, s.reasoning, s.citations, "
            "s.generated_at, s.created_at FROM public.match_scores s "
            f"WHERE {_ORG.format('s.buyer_attio_id')} IS NOT NULL "
            f"AND {_ORG.format('s.seller_attio_id')} IS NOT NULL "
            "ON CONFLICT (id) DO NOTHING"
        ),
    ),
)

MATCH_RESULTS = CopySpec(
    name="match_results",
    skipped=(
        "SELECT r.id::text, CASE WHEN "
        f"{_ORG.format('r.buyer_attio_id')} IS NULL THEN 'parent_missing:organization' "
        "ELSE 'parent_missing:buyer_role' END FROM public.match_results r "
        f"WHERE {_ORG.format('r.buyer_attio_id')} IS NULL "
        f"OR {_BUYER.format('r.buyer_role_id')} IS NULL"
    ),
    statements=(
        _counted(
            "INSERT INTO intake.match_results (id, run_id, buyer_organization_id, "
            "buyer_role_id, rank, seller_organization_id, seller_role_id, mandate_id, "
            "match_score_id, match_score, data_confidence, why_chosen_over_alternatives, "
            "recommended_pitch, risks_and_gaps, status, approved_by, approved_by_slack_id, "
            "decision, decided_at, decision_notes, requested_by, requested_by_slack_id, "
            "model_version, requirement_profile_version, requirement_profile, "
            "candidates_considered, candidates_filtered, filters_skipped, vector_queries, "
            "final_candidate_ids, execution_duration_ms, errors, started_at, completed_at, "
            "metadata, created_at) "
            f"SELECT r.id, r.run_id, {_ORG.format('r.buyer_attio_id')}, "
            f"{_BUYER.format('r.buyer_role_id')}, r.rank, {_ORG.format('r.seller_attio_id')}, "
            f"{_SELLER.format('r.seller_role_id')}, {_MANDATE.format('r.deal_attio_id')}, "
            "(SELECT s.id FROM intake.match_scores s WHERE s.id = r.match_score_id), "
            "r.match_score, r.data_confidence, r.why_chosen_over_alternatives, "
            "r.recommended_pitch, r.risks_and_gaps, r.status, "
            f"{_SLACK_USER.format('r.approved_by')}, r.approved_by, r.decision, r.decided_at, "
            f"r.decision_notes, {_SLACK_USER.format('r.requested_by')}, r.requested_by, "
            "r.model_version, r.requirement_profile_version, r.requirement_profile, "
            "r.candidates_considered, r.candidates_filtered, r.filters_skipped, "
            "r.vector_queries, r.final_candidate_ids, r.execution_duration_ms, r.errors, "
            "r.started_at, r.completed_at, r.metadata, r.created_at "
            "FROM public.match_results r "
            f"WHERE {_ORG.format('r.buyer_attio_id')} IS NOT NULL "
            f"AND {_BUYER.format('r.buyer_role_id')} IS NOT NULL "
            "ON CONFLICT (id) DO NOTHING"
        ),
    ),
)

DISCOVERY_REVIEWS = CopySpec(
    name="discovery_reviews",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO intake.discovery_reviews (place_id, organization_id, org_name, draft, "
            "flagged_at, posted_at) "
            "SELECT d.place_id, (SELECT id FROM core.organizations "
            "WHERE source_place_id = d.place_id), d.org_name, d.draft, d.flagged_at, "
            "d.posted_at FROM public.discovery_reviews d ON CONFLICT (place_id) DO NOTHING"
        ),
    ),
)


def _evidence_statements(table: str, prefix: str) -> tuple[str, str]:
    """The raw input and whole-row evidence each kept enrichment row must cite."""
    body = "convert_to(row_to_json(t)::text, 'UTF8')"
    raw = _counted(
        "INSERT INTO audit.raw_inputs (source, external_id, received_at, content_type, body, "
        "sha256) "
        f"SELECT 'backfill', '{prefix}:' || t.id, t.created_at, 'application/json', {body}, "
        f"encode(sha256({body}), 'hex') FROM public.{table} t "
        "ON CONFLICT (source, external_id) DO NOTHING"
    )
    evidence = _counted(
        "INSERT INTO audit.evidence (raw_input_id, locator_kind, captured_at, cited_by) "
        "SELECT r.id, 'whole', r.received_at, 'system' FROM audit.raw_inputs r "
        f"WHERE r.source = 'backfill' AND r.external_id LIKE '{prefix}:%' "
        "AND NOT EXISTS (SELECT 1 FROM audit.evidence e WHERE e.raw_input_id = r.id)"
    )
    return raw, evidence


def _evidence_for(prefix: str, row_id: str) -> str:
    return (
        "(SELECT e.id FROM audit.raw_inputs r JOIN audit.evidence e ON e.raw_input_id = r.id "
        f"WHERE r.source = 'backfill' AND r.external_id = '{prefix}:' || {row_id} LIMIT 1)"
    )


LINKEDIN_SCANS = CopySpec(
    name="linkedin_scans",
    skipped=(
        "SELECT s.id::text, 'parent_missing:organization' FROM public.linkedin_scans s "
        f"WHERE {_ORG.format('s.org_attio_id')} IS NULL"
    ),
    statements=(
        *_evidence_statements("linkedin_scans", "linkedin_scan"),
        _counted(
            "INSERT INTO intake.linkedin_scans (id, organization_id, seller_role_id, "
            "buyer_role_id, requested_by, requested_by_slack_id, status, error, posts_found, "
            "job_changes_found, contacts_scanned, contacts_without_linkedin, started_at, "
            "finished_at, evidence_id, created_at) "
            f"SELECT s.id, {_ORG.format('s.org_attio_id')}, {_SELLER.format('s.seller_role_id')}, "
            f"{_BUYER.format('s.buyer_role_id')}, {_SLACK_USER.format('s.requested_by')}, "
            "s.requested_by, s.status, s.error, s.posts_found, s.job_changes_found, "
            "s.contacts_scanned, s.contacts_without_linkedin, s.started_at, s.finished_at, "
            f"{_evidence_for('linkedin_scan', 's.id')}, s.created_at "
            f"FROM public.linkedin_scans s WHERE {_ORG.format('s.org_attio_id')} IS NOT NULL "
            "ON CONFLICT (id) DO NOTHING"
        ),
    ),
)

_SIGNAL_SOURCES = "('transcript', 'news', 'linkedin', 'jobs')"
_MEETING_FOR = (
    "(SELECT cm.id FROM public.meetings pm JOIN comms.meetings cm "
    "ON cm.install_id = COALESCE(pm.install_id, 'legacy') "
    "AND cm.local_recording_id = COALESCE(pm.local_recording_id, pm.id::text) "
    "WHERE pm.id = {0})"
)

SIGNALS = CopySpec(
    name="signals",
    skipped=(
        "SELECT s.id::text, CASE WHEN "
        f"{_ORG.format('s.org_attio_id')} IS NULL THEN 'parent_missing:organization' "
        "ELSE 'invalid_value:source' END FROM public.signals s "
        f"WHERE {_ORG.format('s.org_attio_id')} IS NULL "
        f"OR s.source NOT IN {_SIGNAL_SOURCES}"
    ),
    statements=(
        *_evidence_statements("signals", "signal"),
        _counted(
            "INSERT INTO intake.signals (id, organization_id, source, payload, ts, rank, "
            "source_cite, external_id, tool_run_id, meeting_id, linkedin_scan_id, "
            "evidence_id, created_at) "
            f"SELECT s.id, {_ORG.format('s.org_attio_id')}, s.source, s.payload, s.ts, s.rank, "
            "s.source_cite, s.external_id, "
            "(SELECT t.id FROM intake.tool_runs t WHERE t.id = s.tool_run_id), "
            f"{_MEETING_FOR.format('s.meeting_id')}, "
            "(SELECT l.id FROM intake.linkedin_scans l WHERE l.id = s.linkedin_scan_id), "
            f"{_evidence_for('signal', 's.id')}, s.created_at FROM public.signals s "
            f"WHERE {_ORG.format('s.org_attio_id')} IS NOT NULL "
            f"AND s.source IN {_SIGNAL_SOURCES} ON CONFLICT (id) DO NOTHING"
        ),
    ),
)

FEEDBACK_SUBMISSIONS = CopySpec(
    name="feedback_submissions",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO comms.feedback_submissions (id, category, message, contact, "
            "install_id, app_version, platform, email_sent, email_sent_at, created_at) "
            "SELECT id, category, message, contact, install_id, app_version, platform, "
            "email_sent, email_sent_at, created_at FROM public.feedback_submissions "
            "ON CONFLICT (id) DO NOTHING"
        ),
    ),
)

ATTIO_SENT_VALUES = CopySpec(
    name="attio_sent_values",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.attio_sent_values (id, object, record_attio_id, field, value, "
            "baseline, created_at, updated_at) "
            "SELECT id, object, record_attio_id, field, value, baseline, created_at, "
            "updated_at FROM public.attio_sent_values ON CONFLICT DO NOTHING"
        ),
    ),
)

AUTO_CREATE_KEYS = CopySpec(
    name="auto_create_keys",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.auto_create_keys (id, kind, key, record_attio_id, created_at) "
            "SELECT id, kind, key, record_attio_id, created_at FROM public.auto_create_keys "
            "ON CONFLICT DO NOTHING"
        ),
    ),
)

INTERACTION_REVIEW_ITEMS = CopySpec(
    name="interaction_review_items",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO comms.interaction_review_items (id, kind, value, subject, "
            "record_attio_ids, status, notified_at, created_at, updated_at) "
            "SELECT id, kind, value, subject, record_attio_ids, status, notified_at, "
            "created_at, updated_at FROM public.interaction_review_items "
            "ON CONFLICT (id) DO NOTHING"
        ),
    ),
)

ATTIO_SYNC_STATE = CopySpec(
    name="attio_sync_state",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.attio_sync_state (stream, cursor, last_success_at) "
            "SELECT sync_name, last_cursor, last_synced_at FROM public.attio_sync_state "
            "ON CONFLICT (stream) DO NOTHING"
        ),
    ),
)

ATTIO_RAW_EVENTS = CopySpec(
    name="attio_raw_events",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.raw_inputs (source, external_id, received_at, content_type, "
            "body, sha256) "
            "SELECT 'backfill', 'attio_event:' || e.id, e.received_at, 'application/json', "
            "convert_to(e.payload::text, 'UTF8'), "
            "encode(sha256(convert_to(e.payload::text, 'UTF8')), 'hex') "
            "FROM public.attio_raw_events e ON CONFLICT (source, external_id) DO NOTHING"
        ),
    ),
)

_MEETING_STATUS = "CASE m.status WHEN 'completed' THEN 'published' ELSE m.status END"
_MEETING_EXTRAS = (
    "jsonb_build_object('audio_ref', m.audio_ref, 'participants', m.participants, "
    "'metadata', m.metadata, 'org_name_raw', m.org_name_raw, 'meeting_type', m.meeting_type, "
    "'source', m.source, 'summary_json', m.summary_json, 'created_by_ref', m.created_by_ref, "
    "'scribe_meeting_id', m.scribe_meeting_id, 'removed_at', m.removed_at)"
)

# Scribe never fixed the recorder's format, so it may be an email, Slack id or Attio member.
# Prod holds full names ("Jules Chasles") or a first name; a first name must name one user.
_RECORDER = (
    "(SELECT u.id FROM core.users u WHERE u.email = m.created_by_ref "
    "OR u.slack_user_id = m.created_by_ref "
    "OR u.attio_workspace_member_id = m.created_by_ref "
    "OR lower(u.full_name) = lower(m.created_by_ref) "
    "OR (lower(split_part(u.full_name, ' ', 1)) = lower(m.created_by_ref) "
    "AND (SELECT count(*) FROM core.users v WHERE lower(split_part(v.full_name, ' ', 1)) "
    "= lower(m.created_by_ref)) = 1) LIMIT 1)"
)

MEETINGS = CopySpec(
    name="meetings",
    skipped=(
        "SELECT m.id::text, 'recorder_unresolved:' || m.created_by_ref FROM public.meetings m "
        f"WHERE m.created_by_ref IS NOT NULL AND {_RECORDER} IS NULL"
    ),
    statements=(
        _counted(
            "INSERT INTO audit.raw_inputs (source, external_id, received_at, content_type, "
            "body, sha256) "
            f"SELECT 'backfill', 'scribe:' || m.id, m.created_at, 'application/json', "
            f"convert_to({_MEETING_EXTRAS}::text, 'UTF8'), "
            f"encode(sha256(convert_to({_MEETING_EXTRAS}::text, 'UTF8')), 'hex') "
            "FROM public.meetings m ON CONFLICT (source, external_id) DO NOTHING"
        ),
        _counted(
            "INSERT INTO comms.meetings (install_id, local_recording_id, title, occurred_at, "
            "duration_seconds, counterparty_role, organization_id, status, "
            "summary_started_at, gist, attio_note_record_id, raw_input_id, user_notes, "
            "created_at) "
            "SELECT COALESCE(m.install_id, 'legacy'), COALESCE(m.local_recording_id, m.id::text), "
            "m.title, m.occurred_at, m.duration_s, "
            "COALESCE(m.primary_role::text, m.counterparty_role::text), "
            f"{_ORG.format('m.org_id')}, {_MEETING_STATUS}, m.summary_started_at, m.summary, "
            "(SELECT n.attio_id FROM public.notes n WHERE n.id = m.note_id), "
            "(SELECT r.id FROM audit.raw_inputs r WHERE r.source = 'backfill' "
            "AND r.external_id = 'scribe:' || m.id), m.user_notes, m.created_at "
            "FROM public.meetings m ON CONFLICT (install_id, local_recording_id) DO NOTHING"
        ),
        _counted(
            "INSERT INTO comms.meeting_transcripts (meeting_id, transcript) "
            f"SELECT {_MEETING_FOR.format('m.id')}, m.transcript FROM public.meetings m "
            "WHERE m.transcript IS NOT NULL ON CONFLICT (meeting_id) DO NOTHING"
        ),
        # Also fills meetings an earlier run inserted before the recorder was mapped.
        "WITH upd AS (UPDATE comms.meetings cm SET recorded_by = r.user_id FROM ("
        f"SELECT {_MEETING_FOR.format('m.id')} AS meeting_id, {_RECORDER} AS user_id "
        "FROM public.meetings m WHERE m.created_by_ref IS NOT NULL) r "
        "WHERE cm.id = r.meeting_id AND r.user_id IS NOT NULL AND cm.recorded_by IS NULL "
        "RETURNING 1) SELECT count(*) FROM upd",
    ),
)

_EVENT_TYPE = (
    "CASE WHEN a.event_type ~ '^[a-z_]+\\.[a-z_]+$' THEN a.event_type "
    "ELSE 'legacy.' || regexp_replace(lower(a.event_type), '[^a-z_]', '_', 'g') END"
)
_ACTOR_USER = "(SELECT id FROM core.users WHERE attio_workspace_member_id = a.actor_attio_id)"
_EVENT_SOURCES = (
    "('engine', 'slack', 'mcp', 'attio', 'gmail', 'calendar', 'scribe', 'vantagekit', "
    "'drive', 'system')"
)
_SUBJECT_ORG = (
    f"COALESCE({_ORG.format('a.subject_attio_id')}, "
    "(SELECT organization_id FROM core.buyer_roles WHERE attio_entry_id = a.subject_attio_id), "
    "(SELECT organization_id FROM core.seller_roles WHERE attio_entry_id = a.subject_attio_id))"
)

ACTIVITIES = CopySpec(
    name="activities",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.events (occurred_at, event_type, actor_kind, actor_user_id, "
            "mandate_id, organization_id, person_id, source, summary, idempotency_key, detail) "
            f"SELECT a.ts, {_EVENT_TYPE}, "
            f"CASE WHEN {_ACTOR_USER} IS NOT NULL THEN 'user' "
            "WHEN a.actor_type LIKE 'attio%' THEN 'attio' "
            f"ELSE 'system' END, {_ACTOR_USER}, {_MANDATE.format('a.subject_attio_id')}, "
            f"{_SUBJECT_ORG}, {_PERSON.format('a.subject_attio_id')}, "
            f"CASE WHEN a.source IN {_EVENT_SOURCES} THEN a.source ELSE 'system' END, "
            "a.event_type || ' on ' || a.subject_type, 'backfill:activity:' || a.id, "
            "jsonb_build_object('legacy_activity', jsonb_build_object('event_type', a.event_type, "
            "'subject_type', a.subject_type, 'subject_attio_id', a.subject_attio_id, "
            "'subject_uuid', a.subject_uuid, 'actor_type', a.actor_type, 'actor_ref', "
            "a.actor_ref, 'actor_attio_id', a.actor_attio_id, 'source', a.source, 'channel', "
            "a.channel, 'direction', a.direction, 'outcome', a.outcome, 'payload', a.payload, "
            "'tool_run_id', a.tool_run_id, 'ledger_type', a.ledger_type, 'ledger_id', "
            "a.ledger_id, 'idempotency_key', a.idempotency_key)) "
            "FROM public.activities a ON CONFLICT (idempotency_key) DO NOTHING"
        ),
    ),
)

# Stage titles: a status-only title keeps the stage before it, else lead, as #543 does.
_STAGE_ROWS = (
    "WITH ev AS (SELECT e.id, e.ts, m.id AS mandate_id, map.stage_code, map.status_code "
    "FROM public.deal_stage_events e "
    "JOIN core.mandates m ON m.attio_record_id = e.deal_attio_id "
    "LEFT JOIN ref.attio_stage_map map ON map.attio_stage_title = e.to_stage "
    "WHERE NOT EXISTS (SELECT 1 FROM core.mandate_stage_history h "
    "WHERE h.mandate_id = m.id)), "
    "grp AS (SELECT ev.*, count(stage_code) OVER (PARTITION BY mandate_id ORDER BY ts, id) "
    "AS g FROM ev), "
    "filled AS (SELECT grp.*, first_value(stage_code) OVER (PARTITION BY mandate_id, g "
    "ORDER BY ts, id) AS stage_filled FROM grp) "
)

DEAL_STAGE_EVENTS = CopySpec(
    name="deal_stage_events",
    skipped=(
        "SELECT e.id::text, CASE WHEN m.id IS NULL THEN 'parent_missing:mandate' "
        "ELSE 'history_exists' END FROM public.deal_stage_events e "
        "LEFT JOIN core.mandates m ON m.attio_record_id = e.deal_attio_id "
        "WHERE m.id IS NULL OR EXISTS (SELECT 1 FROM core.mandate_stage_history h "
        "WHERE h.mandate_id = m.id AND h.source <> 'backfill')"
    ),
    statements=(
        _counted(
            "INSERT INTO audit.events (occurred_at, event_type, actor_kind, mandate_id, source, "
            "summary, idempotency_key, detail) "
            "SELECT e.ts, 'mandate.stage_changed', 'system', m.id, 'system', "
            "'Stage ' || COALESCE(e.from_stage, '(none)') || ' to ' || e.to_stage, "
            "'backfill:deal_stage_event:' || e.id, "
            "jsonb_build_object('legacy_stage_event', jsonb_build_object('from_stage', "
            "e.from_stage, 'to_stage', e.to_stage, 'source', e.source)) "
            "FROM public.deal_stage_events e "
            "JOIN core.mandates m ON m.attio_record_id = e.deal_attio_id "
            "ON CONFLICT (idempotency_key) DO NOTHING"
        ),
        _counted(
            "INSERT INTO core.mandate_stage_history (mandate_id, stage_code, status_code, "
            "entered_at, left_at, source) "
            f"{_STAGE_ROWS}"
            "SELECT mandate_id, COALESCE(stage_filled, 'lead'), COALESCE(status_code, 'active'), "
            "ts, lead(ts) OVER (PARTITION BY mandate_id ORDER BY ts, id), 'backfill' FROM filled"
        ),
    ),
)

_DEAL_MANDATE = "FROM public.deals d JOIN core.mandates m ON m.attio_record_id = d.attio_id "

LEGACY_COUNTS = CopySpec(
    name="mandate_legacy_counts",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.events (event_type, actor_kind, mandate_id, source, summary, "
            "idempotency_key, detail) "
            "SELECT 'mandate.legacy_counts', 'system', m.id, 'system', "
            "'Legacy Attio deal counts', 'backfill:legacy_counts:' || m.id, "
            "jsonb_build_object('legacy_counts', jsonb_build_object('nda_count', d.nda_count, "
            "'universe_size', d.universe_size, 'shortlist_size', d.shortlist_size, "
            "'tier1_contacted', d.tier1_contacted, 'responses', d.responses, "
            "'counterparty_interested', d.counterparty_interested, 'time_in_stage', "
            "d.time_in_stage::text, 'deal_type', d.deal_type, 'source_mandate_entry_id', "
            f"d.source_mandate_entry_id)) {_DEAL_MANDATE}"
            "ON CONFLICT (idempotency_key) DO NOTHING"
        ),
    ),
)

# Attio titles to card statuses; the deal memo and universe flags only say done or not.
_MATERIAL_ROWS = (
    "SELECT m.id AS mandate_id, k.kind, k.status FROM public.deals d "
    "JOIN core.mandates m ON m.attio_record_id = d.attio_id CROSS JOIN LATERAL (VALUES "
    "('teaser', CASE d.teaser_status WHEN 'Not Started' THEN 'not_started' "
    "WHEN 'In Draft' THEN 'drafted' WHEN 'Advisor Review' THEN 'drafted' "
    "WHEN 'Approved' THEN 'approved' WHEN 'Distributed' THEN 'approved' END), "
    "('client_nda', CASE d.nda_status WHEN 'Not Started' THEN 'not_started' "
    "WHEN 'Circulated' THEN 'sent' WHEN 'Partially Signed' THEN 'sent' "
    "WHEN 'Fully Signed' THEN 'signed' END), "
    "('data_room', CASE WHEN d.data_room_substatus IS NOT NULL THEN 'live' END), "
    "('cim', CASE d.cim_ready WHEN true THEN 'approved' WHEN false THEN 'not_started' END), "
    "('deal_memo', CASE d.deal_memo_ready WHEN true THEN 'approved' "
    "WHEN false THEN 'not_started' END), "
    "('buyer_universe', CASE WHEN d.universe_constructed THEN 'approved' END)"
    ") AS k(kind, status) WHERE k.status IS NOT NULL"
)

MATERIALS = CopySpec(
    name="mandate_materials",
    skipped=(
        "SELECT d.attio_id, 'unmapped_title:' || x.field || ':' || x.title FROM public.deals d "
        "CROSS JOIN LATERAL (VALUES ('teaser_status', d.teaser_status), "
        "('nda_status', d.nda_status)) AS x(field, title) WHERE x.title IS NOT NULL "
        "AND x.title NOT IN ('Not Started', 'In Draft', 'Advisor Review', 'Approved', "
        "'Distributed', 'Circulated', 'Partially Signed', 'Fully Signed')"
    ),
    statements=(
        _counted(
            "INSERT INTO docs.materials (mandate_id, kind_code, status, status_changed_at) "
            f"SELECT mandate_id, kind, status, now() FROM ({_MATERIAL_ROWS}) r "
            "ON CONFLICT (mandate_id, kind_code) DO NOTHING"
        ),
    ),
)

# An advisor title is a first name; it matches the workspace member with that first name.
_FIRST_NAME_MATCHES = (
    "(SELECT count(*) FROM core.users u WHERE lower(split_part(u.full_name, ' ', 1)) = "
    "lower(a.title))"
)
# Only a first name that names exactly one user joins the team; two users would both join.
_ADVISORS = (
    "SELECT m.id AS mandate_id, u.id AS user_id, u.full_name FROM public.deals d "
    "JOIN core.mandates m ON m.attio_record_id = d.attio_id "
    "CROSS JOIN LATERAL unnest(d.assigned_advisor) AS a(title) "
    "JOIN core.users u ON lower(split_part(u.full_name, ' ', 1)) = lower(a.title) "
    f"WHERE {_FIRST_NAME_MATCHES} = 1"
)

MANDATE_TEAM = CopySpec(
    name="mandate_team",
    skipped=(
        "SELECT d.attio_id, CASE WHEN "
        f"{_FIRST_NAME_MATCHES} = 0 THEN 'advisor_unresolved:' || a.title "
        "ELSE 'advisor_ambiguous:' || a.title END FROM public.deals d "
        "CROSS JOIN LATERAL unnest(d.assigned_advisor) AS a(title) "
        f"WHERE {_FIRST_NAME_MATCHES} <> 1"
    ),
    statements=(
        _counted(
            "INSERT INTO audit.events (event_type, actor_kind, mandate_id, source, summary, "
            "idempotency_key) "
            "SELECT DISTINCT 'mandate.team_set', 'system', mandate_id, 'system', "
            "'Mandate team from Attio assigned advisors', "
            f"'backfill:mandate_team:' || mandate_id FROM ({_ADVISORS}) t "
            "ON CONFLICT (idempotency_key) DO NOTHING"
        ),
        _counted(
            "INSERT INTO core.mandate_team (mandate_id, user_id, team_role) "
            f"SELECT DISTINCT mandate_id, user_id, 'advisor' FROM ({_ADVISORS}) t "
            "ON CONFLICT DO NOTHING"
        ),
        # The team table has no capture trigger, so its change is recorded on the mandate.
        _counted(
            "INSERT INTO audit.record_changes (event_id, table_name, record_id, field_code, "
            "new_value) "
            "SELECT e.id, 'core.mandates', t.mandate_id, 'team', "
            "string_agg(DISTINCT t.full_name, ', ' ORDER BY t.full_name) "
            f"FROM ({_ADVISORS}) t JOIN audit.events e "
            "ON e.idempotency_key = 'backfill:mandate_team:' || t.mandate_id "
            "GROUP BY e.id, t.mandate_id "
            "ON CONFLICT (event_id, table_name, record_id, field_code) DO NOTHING"
        ),
    ),
)

_RETAINER = (
    "CASE WHEN d.retainer_amount IS NOT NULL AND COALESCE(d.retainer_amount ->> 'currency', "
    "'USD') = 'USD' THEN (d.retainer_amount ->> 'amount')::numeric END"
)

# Attio fees are percents (3, 5), but one deal holds 0.03: a value under 1 is a fraction.
_FEE_PCT = "CASE WHEN d.fee > 0 AND d.fee < 1 THEN d.fee * 100 ELSE d.fee END"

ENGAGEMENT_TERMS = CopySpec(
    name="engagement_terms",
    skipped=(
        "SELECT d.attio_id, CASE WHEN d.fee > 100 OR d.fee < 0 THEN 'invalid_value:fee' "
        "ELSE 'inferred_value:agreement_type=structured' END "
        f"{_DEAL_MANDATE}WHERE (d.fee IS NOT NULL OR d.retainer_amount IS NOT NULL) "
        "AND (d.fee > 100 OR d.fee < 0 OR m.side = 'sell') "
        "UNION ALL SELECT d.attio_id, 'invalid_value:retainer_currency' FROM public.deals d "
        "WHERE d.retainer_amount IS NOT NULL "
        "AND COALESCE(d.retainer_amount ->> 'currency', 'USD') <> 'USD' "
        "UNION ALL SELECT d.attio_id, 'inferred_value:fee_from_fraction=' || d.fee "
        "FROM public.deals d WHERE d.fee > 0 AND d.fee < 1"
    ),
    statements=(
        _counted(
            "INSERT INTO docs.engagement_terms (mandate_id, agreement_type, fee_pct, "
            "retainer_usd) "
            "SELECT m.id, CASE m.side WHEN 'buy' THEN 'buy_side' ELSE 'structured' END, "
            f"{_FEE_PCT}, {_RETAINER} {_DEAL_MANDATE}"
            "WHERE (d.fee IS NOT NULL OR d.retainer_amount IS NOT NULL) "
            "AND (d.fee IS NULL OR d.fee BETWEEN 0 AND 100) "
            "ON CONFLICT (mandate_id) DO NOTHING"
        ),
    ),
)

_SHORTLIST_AT = (
    "(SELECT (i ->> 'active_from')::timestamptz FROM jsonb_array_elements("
    "CASE WHEN jsonb_typeof(d.raw_attio -> 'values' -> 'shortlist_approved') = 'array' "
    "THEN d.raw_attio -> 'values' -> 'shortlist_approved' ELSE '[]'::jsonb END) i "
    "WHERE i ->> 'value' = 'true' AND i ->> 'active_until' IS NULL LIMIT 1)"
)
_SHORTLIST_KEY = "backfill:shortlist_approved_at"

SHORTLIST_APPROVED_AT = CopySpec(
    name="mandate_shortlist_approved_at",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.events (event_type, actor_kind, source, summary, "
            "idempotency_key) VALUES ('mandate.shortlist_backfilled', 'system', 'system', "
            f"'Shortlist approval times from Attio', '{_SHORTLIST_KEY}') "
            "ON CONFLICT (idempotency_key) DO NOTHING"
        ),
        # The capture trigger refuses an UPDATE unless the transaction names its event.
        "SELECT 0 FROM (SELECT set_config('wusool.event_id', (SELECT id::text FROM "
        f"audit.events WHERE idempotency_key = '{_SHORTLIST_KEY}'), true)) s",
        "WITH upd AS (UPDATE core.mandates m SET shortlist_approved_at = x.at FROM ("
        f"SELECT d.attio_id, {_SHORTLIST_AT} AS at FROM public.deals d "
        "WHERE d.shortlist_approved) x WHERE m.attio_record_id = x.attio_id "
        "AND x.at IS NOT NULL AND m.shortlist_approved_at IS DISTINCT FROM x.at "
        "RETURNING 1) SELECT count(*) FROM upd",
    ),
)

_ENRICHMENT = (
    "jsonb_build_object('past_employers', p.past_employers, 'education', p.education, "
    "'enrichment', p.enrichment)"
)
_HAS_ENRICHMENT = (
    "(p.past_employers <> '[]'::jsonb OR p.education <> '[]'::jsonb OR p.enrichment <> '{}'::jsonb)"
)

PERSON_ENRICHMENT = CopySpec(
    name="person_enrichment",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.raw_inputs (source, external_id, content_type, body, sha256) "
            "SELECT 'backfill', 'enrichment:' || p.attio_id, 'application/json', "
            f"convert_to({_ENRICHMENT}::text, 'UTF8'), "
            f"encode(sha256(convert_to({_ENRICHMENT}::text, 'UTF8')), 'hex') "
            f"FROM public.person p WHERE {_HAS_ENRICHMENT} "
            "ON CONFLICT (source, external_id) DO NOTHING"
        ),
        _counted(
            "INSERT INTO audit.events (event_type, actor_kind, person_id, source, summary, "
            "idempotency_key, raw_input_id) "
            "SELECT 'person.enriched', 'system', c.id, 'system', "
            "'Legacy enrichment: past employers, education and enrichment', "
            "'backfill:enrichment:' || p.attio_id, r.id FROM public.person p "
            "JOIN core.people c ON c.attio_record_id = p.attio_id "
            "JOIN audit.raw_inputs r ON r.source = 'backfill' "
            "AND r.external_id = 'enrichment:' || p.attio_id "
            f"WHERE {_HAS_ENRICHMENT} ON CONFLICT (idempotency_key) DO NOTHING"
        ),
    ),
)

USER_ACCESS = CopySpec(
    name="user_access",
    skipped=None,
    statements=(
        _counted(
            "INSERT INTO audit.events (event_type, actor_kind, source, summary, "
            "idempotency_key, detail) "
            "SELECT 'user.legacy_access', 'system', 'system', "
            "'Attio access level for ' || u.name, 'backfill:user_access:' || u.attio_id, "
            "jsonb_build_object('legacy_access', jsonb_build_object("
            "'attio_workspace_member_id', u.attio_id, 'core_user_id', c.id, "
            "'access', u.access)) FROM public.users u "
            "LEFT JOIN core.users c ON c.attio_workspace_member_id = u.attio_id "
            "ON CONFLICT (idempotency_key) DO NOTHING"
        ),
    ),
)


def _item_text(column: str) -> str:
    """A summary item is a plain string, or an object carrying its text."""
    return (
        f"CASE jsonb_typeof({column}) WHEN 'string' THEN {column} #>> '{{}}' "
        f"ELSE {column} ->> 'text' END"
    )


def _array(expression: str) -> str:
    return f"CASE WHEN jsonb_typeof({expression}) = 'array' THEN {expression} ELSE '[]'::jsonb END"


_SUMMARY_ITEMS = (
    "SELECT m.id AS pm, 'note' AS kind, n.v ->> 'topic' AS topic, "
    f"{_item_text('pt.v')} AS body, n.ord * 1000 + pt.ord AS ord FROM public.meetings m "
    f"CROSS JOIN LATERAL jsonb_array_elements({_array("m.summary_json -> 'notes'")}) "
    "WITH ORDINALITY n(v, ord) "
    f"CROSS JOIN LATERAL jsonb_array_elements({_array("n.v -> 'points'")}) "
    "WITH ORDINALITY pt(v, ord) "
    f"UNION ALL SELECT m.id, k.kind, NULL, {_item_text('e.v')}, e.ord FROM public.meetings m "
    "CROSS JOIN (VALUES ('decisions', 'decision'), ('action_items', 'action_item'), "
    "('claims_to_verify', 'claim_to_verify'), ('risks', 'risk'), ('keywords', 'keyword')) "
    "AS k(field, kind) "
    f"CROSS JOIN LATERAL jsonb_array_elements({_array('m.summary_json -> k.field')}) "
    "WITH ORDINALITY e(v, ord)"
)

# Summary items are not written: util.require_citation() refuses every row at commit (it reads
# NEW.status, a blurb column), and legacy items carry no transcript citations. The full
# summary_json stays in each meeting's backfill raw input; each meeting with items is listed.
MEETING_SUMMARIES = CopySpec(
    name="meeting_summaries",
    skipped=(
        "SELECT i.pm::text, 'deferred:summary_items_need_citation=' || count(*) "
        f"FROM ({_SUMMARY_ITEMS}) i WHERE i.body IS NOT NULL AND i.body <> '' GROUP BY i.pm"
    ),
    statements=(
        "WITH upd AS (UPDATE comms.meetings cm SET deal_momentum = pm.summary_json ->> "
        "'deal_momentum' FROM public.meetings pm WHERE cm.install_id = "
        "COALESCE(pm.install_id, 'legacy') AND cm.local_recording_id = "
        "COALESCE(pm.local_recording_id, pm.id::text) AND cm.deal_momentum IS NULL "
        "AND COALESCE(pm.summary_json ->> 'deal_momentum', '') <> '' RETURNING 1) "
        "SELECT count(*) FROM upd",
    ),
)

# Email and calendar: one delegated Google connection per mailbox, as #568's ensure_delegated
# writes it; a user's existing live row is reused, never duplicated (Sinan and Abhay, 5 Dec).
_MAILBOXES = (
    "(SELECT DISTINCT lower(x.mailbox) AS mailbox FROM (SELECT mailbox FROM public.interactions "
    "UNION SELECT mailbox FROM public.mailbox_sync_cursors) x)"
)
# The mailbox's user: the same address, else the one user with the same name before the @
# (prod users are @dopaminecap.com, the mailboxes @wusoolcapital.com).
_MAILBOX_USER = (
    "(SELECT u.id FROM core.users u WHERE lower(u.email) = lower({0}) "
    "OR (lower(split_part(u.email, '@', 1)) = lower(split_part({0}, '@', 1)) "
    "AND (SELECT count(*) FROM core.users v WHERE lower(split_part(v.email, '@', 1)) "
    "= lower(split_part({0}, '@', 1))) = 1) "
    "ORDER BY lower(u.email) = lower({0}) DESC LIMIT 1)"
)
_CONNECTION = (
    "(SELECT c.id FROM comms.user_connections c WHERE c.user_id = "
    + _MAILBOX_USER
    + " AND c.connector_code = 'google' AND c.revoked_at IS NULL "
    "AND lower({0}) = ANY (:mailboxes) LIMIT 1)"
)
_FROM_EMAIL = (
    "(SELECT p.email FROM public.interaction_participants p WHERE p.interaction_id = i.id "
    "AND p.role = 'from' ORDER BY p.email LIMIT 1)"
)

EMAIL_CALENDAR = CopySpec(
    name="email_calendar",
    skipped=(
        "SELECT m.mailbox, CASE WHEN NOT (m.mailbox = ANY (:mailboxes)) "
        "THEN 'mailbox_not_delegated:' || m.mailbox ELSE 'user_missing:' || m.mailbox END "
        f"FROM {_MAILBOXES} m WHERE NOT (m.mailbox = ANY (:mailboxes)) "
        f"OR {_MAILBOX_USER.format('m.mailbox')} IS NULL "
        "UNION ALL SELECT m.mailbox, 'inferred_value:mailbox_user=' || u.email "
        f"FROM {_MAILBOXES} m JOIN core.users u ON u.id = {_MAILBOX_USER.format('m.mailbox')} "
        "WHERE lower(u.email) <> m.mailbox"
    ),
    statements=(
        _counted(
            "INSERT INTO comms.user_connections (user_id, connector_code, account_label, "
            "secret_arn, scopes, status, connected_at) "
            "SELECT u.id, 'google', m.mailbox, 'delegated', '', 'connected', now() "
            f"FROM {_MAILBOXES} m JOIN core.users u ON u.id = {_MAILBOX_USER.format('m.mailbox')} "
            "WHERE m.mailbox = ANY (:mailboxes) AND NOT EXISTS (SELECT 1 FROM "
            "comms.user_connections c WHERE c.user_id = u.id AND c.connector_code = 'google' "
            "AND c.revoked_at IS NULL) ON CONFLICT DO NOTHING"
        ),
        _counted(
            "INSERT INTO comms.email_threads (connection_id, gmail_thread_id, subject) "
            "SELECT DISTINCT ON (conn, thread) conn, thread, subject FROM (SELECT "
            f"{_CONNECTION.format('i.mailbox')} AS conn, COALESCE(i.thread_id, i.source_id) "
            "AS thread, i.subject, i.occurred_at FROM public.interactions i "
            "WHERE i.channel = 'email') s WHERE conn IS NOT NULL "
            "ORDER BY conn, thread, occurred_at ON CONFLICT DO NOTHING"
        ),
        _counted(
            "INSERT INTO comms.email_messages (thread_id, gmail_message_id, direction, sent_at, "
            "from_email) "
            "SELECT t.id, i.source_id, COALESCE(i.direction, CASE WHEN lower("
            f"{_FROM_EMAIL}) = lower(i.mailbox) THEN 'outbound' ELSE 'inbound' END), "
            f"i.occurred_at, COALESCE({_FROM_EMAIL}, i.mailbox) FROM public.interactions i "
            "JOIN comms.email_threads t ON t.connection_id = "
            f"{_CONNECTION.format('i.mailbox')} "
            "AND t.gmail_thread_id = COALESCE(i.thread_id, i.source_id) "
            "WHERE i.channel = 'email' ON CONFLICT DO NOTHING"
        ),
        _counted(
            "INSERT INTO comms.email_participants (message_id, email, role, display_name, "
            "person_id, organization_id) "
            "SELECT msg.id, p.email, p.role, p.display_name, "
            f"{_PERSON.format('p.person_attio_id')}, {_ORG.format('p.organization_attio_id')} "
            "FROM public.interaction_participants p "
            "JOIN public.interactions i ON i.id = p.interaction_id AND i.channel = 'email' "
            "JOIN comms.email_threads t ON t.connection_id = "
            f"{_CONNECTION.format('i.mailbox')} "
            "AND t.gmail_thread_id = COALESCE(i.thread_id, i.source_id) "
            "JOIN comms.email_messages msg ON msg.thread_id = t.id "
            "AND msg.gmail_message_id = i.source_id "
            "WHERE p.role IN ('from', 'to', 'cc') ON CONFLICT DO NOTHING"
        ),
        _counted(
            "INSERT INTO comms.calendar_events (connection_id, google_event_id, starts_at, "
            "ends_at, title, is_cancelled) "
            f"SELECT {_CONNECTION.format('i.mailbox')}, i.source_id, i.occurred_at, "
            "i.occurred_at, i.subject, i.cancelled FROM public.interactions i "
            f"WHERE i.channel = 'meeting' AND {_CONNECTION.format('i.mailbox')} IS NOT NULL "
            "ON CONFLICT DO NOTHING"
        ),
        _counted(
            "INSERT INTO comms.calendar_attendees (event_id, email, person_id, display_name, "
            "is_organizer) "
            "SELECT DISTINCT ON (e.id, lower(p.email)) e.id, p.email, "
            f"{_PERSON.format('p.person_attio_id')}, p.display_name, p.role = 'from' "
            "FROM public.interaction_participants p "
            "JOIN public.interactions i ON i.id = p.interaction_id AND i.channel = 'meeting' "
            "JOIN comms.calendar_events e ON e.connection_id = "
            f"{_CONNECTION.format('i.mailbox')} AND e.google_event_id = i.source_id "
            "ORDER BY e.id, lower(p.email), p.role = 'from' DESC ON CONFLICT DO NOTHING"
        ),
        _counted(
            "INSERT INTO comms.sync_cursors (connection_id, stream, cursor, backfill_page_token, "
            "backfill_completed_at, last_synced_at) "
            f"SELECT {_CONNECTION.format('s.mailbox')}, s.source, s.cursor, "
            "s.backfill_page_token, s.backfill_completed_at, s.last_synced_at "
            f"FROM public.mailbox_sync_cursors s WHERE {_CONNECTION.format('s.mailbox')} "
            "IS NOT NULL ON CONFLICT DO NOTHING"
        ),
    ),
)

# Empty on prod when counted (Sinan, 5 Dec): any row found now is reported, never skipped.
EMPTY_TABLES = CopySpec(
    name="empty_tables_check",
    skipped=(
        "SELECT t.name, 'unexpected_rows:' || t.n FROM (VALUES "
        "('documents', (SELECT count(*) FROM public.documents)), "
        "('seller_financials', (SELECT count(*) FROM public.seller_financials)), "
        "('scorecards', (SELECT count(*) FROM public.scorecards)), "
        "('investor_lender_roles', (SELECT count(*) FROM public.investor_lender_roles))"
        ") AS t(name, n) WHERE t.n > 0"
    ),
    statements=(),
)

# Dependency order: meetings before signals, tool runs and scans before signals.
COPIES: tuple[CopySpec, ...] = (
    TOOL_RUNS,
    COMMAND_RUNS,
    MATCH_SCORES,
    MATCH_RESULTS,
    DISCOVERY_REVIEWS,
    MEETINGS,
    LINKEDIN_SCANS,
    SIGNALS,
    FEEDBACK_SUBMISSIONS,
    ATTIO_SENT_VALUES,
    AUTO_CREATE_KEYS,
    INTERACTION_REVIEW_ITEMS,
    ATTIO_SYNC_STATE,
    ATTIO_RAW_EVENTS,
    ACTIVITIES,
    DEAL_STAGE_EVENTS,
    LEGACY_COUNTS,
    MATERIALS,
    MANDATE_TEAM,
    ENGAGEMENT_TERMS,
    SHORTLIST_APPROVED_AT,
    PERSON_ENRICHMENT,
    USER_ACCESS,
    MEETING_SUMMARIES,
    EMAIL_CALENDAR,
    EMPTY_TABLES,
)
