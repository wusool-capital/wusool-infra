"""Maps a public meeting onto the `comms.meetings` core row it mirrors into."""

from app.modules.crm import CoreMeeting
from app.modules.meetings.domain.meeting_record import MeetingRecord

_CORE_STATUS = {"summarizing": "summarizing", "completed": "published", "failed": "failed"}


def to_core_meeting(record: MeetingRecord) -> CoreMeeting | None:
    """None for a meeting without a desktop recording key, since core keys on it."""
    if record.install_id is None or record.local_recording_id is None:
        return None
    return CoreMeeting(
        install_id=record.install_id,
        local_recording_id=record.local_recording_id,
        status=_CORE_STATUS.get(record.status, record.status),
        occurred_at=record.occurred_at,
        title=record.title,
        duration_seconds=record.duration_s,
        counterparty_role=record.counterparty_role,
        organization_attio_id=record.org_id,
        attio_note_record_id=str(record.note_id) if record.note_id is not None else None,
        summary_started_at=record.summary_started_at,
    )
