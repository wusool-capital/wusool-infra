from uuid import uuid4

import pytest

from app.modules.events import EventInput, RawInput


def _event(**overrides: object) -> EventInput:
    base: dict[str, object] = {
        "event_type": "organization.updated",
        "actor_kind": "system",
        "source": "attio",
        "summary": "Organization updated from Attio",
    }
    return EventInput(**{**base, **overrides})  # type: ignore[arg-type]


def test_accepts_a_well_formed_event() -> None:
    assert _event().event_type == "organization.updated"


@pytest.mark.parametrize("bad", ["organization", "Organization.updated", "org.up-dated", "a.b.c"])
def test_rejects_an_event_type_the_database_would_refuse(bad: str) -> None:
    with pytest.raises(ValueError, match="event_type"):
        _event(event_type=bad)


def test_rejects_a_blank_summary() -> None:
    with pytest.raises(ValueError, match="summary"):
        _event(summary="  ")


def test_a_user_event_needs_the_user() -> None:
    with pytest.raises(ValueError, match="actor_user_id"):
        _event(actor_kind="user")
    assert _event(actor_kind="user", actor_user_id=uuid4()).actor_user_id is not None


def test_raw_input_is_capped_at_50_mb() -> None:
    with pytest.raises(ValueError, match="50 MB"):
        RawInput(source="attio_webhook", content_type="application/json", body=b"x" * 52_428_801)
