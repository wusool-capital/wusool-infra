"""Calendar write is asked for but never required, so grants made before it keep working."""

from app.modules.connections.bootstrap import GOOGLE_REQUESTED_SCOPES, GOOGLE_REQUIRED_SCOPES
from app.modules.google_workspace import CALENDAR_EVENTS, CALENDAR_READONLY, GMAIL_READONLY


def test_a_read_only_grant_still_connects() -> None:
    assert frozenset({GMAIL_READONLY, CALENDAR_READONLY}) >= GOOGLE_REQUIRED_SCOPES
    assert CALENDAR_EVENTS not in GOOGLE_REQUIRED_SCOPES


def test_everything_required_is_also_requested() -> None:
    assert GOOGLE_REQUIRED_SCOPES <= set(GOOGLE_REQUESTED_SCOPES)
    assert CALENDAR_EVENTS in GOOGLE_REQUESTED_SCOPES
