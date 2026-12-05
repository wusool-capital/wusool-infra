"""The mirror's tally: outcomes per entity, and skips per reason."""

import pytest

from app.modules.crm import MirrorEntity, MirrorOutcome, MirrorTally, SkipCode, SkipReason
from app.modules.crm.domain.core_records import counterparty_status, parent_missing, ref_missing


def test_skip_reason_renders_code_and_detail() -> None:
    assert str(ref_missing("mandate_stages")) == "ref_missing:mandate_stages"
    assert str(parent_missing("organization")) == "parent_missing:organization"


def test_skip_reason_without_detail_renders_code_only() -> None:
    assert str(SkipReason(code=SkipCode.OWNER_MISSING)) == "owner_missing"


def test_tally_counts_outcomes_per_entity() -> None:
    tally = MirrorTally()
    tally.record(MirrorEntity.ORGANIZATION, MirrorOutcome.WRITTEN)
    tally.record(MirrorEntity.ORGANIZATION, MirrorOutcome.WRITTEN)
    tally.record(MirrorEntity.ORGANIZATION, MirrorOutcome.UNCHANGED)
    tally.record(MirrorEntity.PERSON, MirrorOutcome.WRITTEN)

    assert tally.count(MirrorEntity.ORGANIZATION, MirrorOutcome.WRITTEN) == 2
    assert tally.count(MirrorEntity.ORGANIZATION, MirrorOutcome.UNCHANGED) == 1
    assert tally.count(MirrorEntity.PERSON, MirrorOutcome.WRITTEN) == 1


def test_tally_counts_skips_per_reason() -> None:
    tally = MirrorTally()
    tally.record(MirrorEntity.MANDATE, MirrorOutcome.SKIPPED, ref_missing("mandate_stages"))
    tally.record(MirrorEntity.MANDATE, MirrorOutcome.SKIPPED, ref_missing("mandate_stages"))
    tally.record(MirrorEntity.MANDATE, MirrorOutcome.SKIPPED, parent_missing("client"))

    assert (
        tally.count(MirrorEntity.MANDATE, MirrorOutcome.SKIPPED, ref_missing("mandate_stages")) == 2
    )
    assert tally.count(MirrorEntity.MANDATE, MirrorOutcome.SKIPPED, parent_missing("client")) == 1
    assert tally.skipped_total() == 3


def test_tally_lines_are_sorted_and_carry_reason_text() -> None:
    tally = MirrorTally()
    tally.record(MirrorEntity.PERSON, MirrorOutcome.WRITTEN)
    tally.record(MirrorEntity.MANDATE, MirrorOutcome.SKIPPED, ref_missing("mandate_stages"))

    lines = tally.lines()

    assert [(line.entity, line.outcome) for line in lines] == [
        (MirrorEntity.MANDATE, MirrorOutcome.SKIPPED),
        (MirrorEntity.PERSON, MirrorOutcome.WRITTEN),
    ]
    assert lines[0].reason == "ref_missing:mandate_stages"
    assert lines[1].reason is None
    assert lines[0].count == 1


@pytest.mark.parametrize(
    ("stage", "status", "expected"),
    [
        ("qualified", "active", "not_contacted"),
        ("engaged", "on_hold", "contacted"),
        ("outreach", "active", "initial_conversations"),
        ("non_binding_offers", "active", "loi"),
        ("closing", "active", "bidding_offer"),
        ("closed", "active", "closed"),
        ("due_diligence", "passed", "passed"),
        ("lead", "lost", "passed"),
    ],
)
def test_a_pairing_stage_maps_to_how_far_the_target_got(
    stage: str, status: str, expected: str
) -> None:
    assert counterparty_status(stage, status) == expected
