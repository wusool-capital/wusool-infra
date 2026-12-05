"""Pure mapping from public attio_sync params to core records."""

from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import cast

from app.modules.attio.domain.records import AttioRecord, AttioValueEntry
from app.modules.crm import CoreInteractionStats, CoreMandate, CoreMandateStats, CorePairDeal
from app.modules.ddl_commands.persistence.attio_sync_types import (
    BuyerRoleParams,
    OrganizationParams,
    SellerRoleParams,
)
from app.modules.ddl_commands.persistence.core_projection import (
    deal_creator,
    normalised_email,
    normalised_emails,
    project_buyer_role,
    project_interaction_stats,
    project_mandate,
    project_note,
    project_organization,
    project_person,
    project_seller_role,
    registrable_domain,
    registrable_domains,
    usd,
)


def test_usd_keeps_only_usd_amounts() -> None:
    assert usd({"amount": 1234.5, "currency": "USD"}) == Decimal("1234.5")
    assert usd({"amount": 10.0, "currency": None}) == Decimal("10.0")
    assert usd({"amount": 10.0, "currency": "AED"}) is None
    assert usd(None) is None


def test_registrable_domain_strips_scheme_path_and_subdomains() -> None:
    assert registrable_domain("https://www.acme.co.uk/about") == "acme.co.uk"
    assert registrable_domain("Acme.COM") == "acme.com"


def test_registrable_domain_rejects_non_domains() -> None:
    assert registrable_domain("") is None
    assert registrable_domain("localhost") is None


def test_registrable_domains_dedupe_and_keep_order() -> None:
    assert registrable_domains(["acme.com", "www.acme.com", "acme.co"]) == (
        "acme.com",
        "acme.co",
    )


def test_normalised_email_validates_and_lowercases() -> None:
    assert normalised_email("Jane.Doe@Acme.com") == "jane.doe@acme.com"
    assert normalised_email("not-an-email") is None


def test_normalised_emails_drop_invalid_and_duplicates() -> None:
    assert normalised_emails(["A@x.com", "bad", "a@x.com", "b@x.com"]) == (
        "a@x.com",
        "b@x.com",
    )


def test_project_organization_maps_public_fields_onto_core() -> None:
    record = project_organization(
        {
            "attio_id": "org-1",
            "name": "Acme",
            "description": None,
            "type": [],
            "client_type": "Fundraising, M&A",
            "sector_focus": [],
            "stage_focus": [],
            "geographic_focus": [],
            "hq_country": "UAE",
            "region": "GCC",
            "domains": ["https://www.acme.com", "acme.co"],
            "categories": [],
            "relationship_status": "Active",
            "connection_strength": None,
            "owner_attio_id": "member-1",
            "last_interaction_at": None,
            "first_interaction_at": None,
            "next_interaction_at": None,
            "first_email_interaction_at": None,
            "last_email_interaction_at": None,
            "first_calendar_interaction_at": None,
            "last_calendar_interaction_at": None,
            "next_calendar_interaction_at": None,
            "last_interaction_channel": None,
            "last_interaction_subject": None,
            "last_interaction_owner": None,
            "strongest_connection_user": None,
            "funding_raised": {"amount": 5000000.0, "currency": "USD"},
            "estimated_arr": None,
            "raw_attio": {},
            "angellist": None,
            "facebook": None,
            "instagram": None,
            "twitter": None,
            "twitter_follower_count": 42,
            "foundation_date": date(2015, 1, 1),
            "ticket_size": "1-5m",
            "lead_source": None,
            "lead_source_detail": None,
            "is_active": None,
            "employee_range": None,
            "linkedin": "https://linkedin.com/company/acme",
            "logo_url": None,
            "source_place_id": None,
        }
    )

    assert record.attio_record_id == "org-1"
    assert record.domains == ("acme.com", "acme.co")
    assert record.funding_raised_usd == Decimal("5000000.0")
    assert record.client_type_text == "Fundraising, M&A"
    assert record.founded_on == date(2015, 1, 1)
    assert record.ticket_size_text == "1-5m"
    assert record.owner_attio_id == "member-1"
    assert record.is_active is True


def test_project_person_keeps_valid_emails_only() -> None:
    params = _person_params(email=["Jane@Acme.com", "broken"])

    record = project_person(params)

    assert record.emails == ("jane@acme.com",)
    assert record.full_name == "Jane"


def test_project_mandate_treats_a_seller_as_the_client_when_present() -> None:
    record = project_mandate(_deal_params(seller_id="org-seller", buyer_id=None))

    assert isinstance(record, CoreMandate)
    assert record.side == "sell"
    assert record.client_attio_id == "org-seller"


def test_a_deal_naming_both_parties_is_a_pairing_not_a_mandate() -> None:
    # `/find-match` approval creates these: a target seller for the buyer.
    record = project_mandate(_deal_params(seller_id="org-seller", buyer_id="org-buyer"))

    assert record == CorePairDeal(
        attio_record_id="deal-1",
        buyer_attio_id="org-buyer",
        seller_attio_id="org-seller",
        stage_title="Stage",
        owner_attio_id="member-1",
    )


def test_project_mandate_falls_back_to_the_buyer_side() -> None:
    record = project_mandate(_deal_params(seller_id=None, buyer_id="person-1"))

    assert isinstance(record, CoreMandate)
    assert record.side == "buy"
    assert record.client_attio_id == "person-1"


def test_project_mandate_without_either_party_has_no_side() -> None:
    record = project_mandate(_deal_params(seller_id=None, buyer_id=None))

    assert record == CoreMandate(
        attio_record_id="deal-1",
        name="Deal",
        owner_attio_id="member-1",
        stage_title="Stage",
        deal_value_usd=None,
        estimated_deal_value_usd=None,
        interaction_stats=CoreMandateStats(),
    )


def test_project_note_lowercases_type_and_role() -> None:
    record = project_note(
        {
            "id": "note-1",
            "attio_id": "note-1",
            "organization_id": None,
            "person_id": None,
            "buyer_role_entry_id": None,
            "seller_role_entry_id": None,
            "note_type": "Meeting",
            "primary_role": "Buyer",
            "content": None,
            "created_at": None,
            "raw_attio": {},
        }
    )

    assert record.note_type == "meeting"
    assert record.primary_role == "buyer"
    assert record.content == ""
    assert record.noted_at is None


_TOUCHED = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def _person_params(*, email: list[str]) -> dict[str, object]:
    return {
        "attio_id": "person-1",
        "name": "Jane",
        "role": None,
        "company_attio_id": None,
        "email": email,
        "linkedin": None,
        "relationship_status": None,
        "connection_strength": None,
        "owner_attio_id": None,
        "last_interaction_at": None,
        "first_interaction_at": None,
        "next_interaction_at": None,
        "first_email_interaction_at": None,
        "last_email_interaction_at": None,
        "first_calendar_interaction_at": None,
        "last_calendar_interaction_at": None,
        "next_calendar_interaction_at": None,
        "last_interaction_channel": None,
        "last_interaction_subject": None,
        "last_interaction_owner": None,
        "strongest_connection_user": None,
        "lead_source": None,
        "lead_source_detail": None,
        "job_title": None,
        "contact_type": None,
        "phone": None,
        "avatar_url": None,
        "angellist": None,
        "facebook": None,
        "instagram": None,
        "twitter": None,
        "twitter_follower_count": None,
        "raw_attio": {},
    }


def _deal_params(*, seller_id: str | None, buyer_id: str | None) -> dict[str, object]:
    return {
        "attio_id": "deal-1",
        "name": "Deal",
        "stage": "Stage",
        "owner_attio_id": "member-1",
        "buyer_id": buyer_id,
        "seller_id": seller_id,
        "deal_status": None,
        "value": None,
        "estimated_deal_value_usd": None,
        "mandate_start_date": None,
        "mandate_expiry_date": None,
        "contract_signed_date": None,
        "exclusivity_date": None,
        "expected_close_date": None,
        "last_interaction_at": None,
        "next_interaction_at": None,
        "last_interaction_subject": None,
        "last_interaction_owner": None,
        "connection_strength": None,
        "raw_attio": {},
    }


def _created_by(actor_type: str) -> dict[str, object]:
    return {
        "values": {
            "created_by": [
                {"referenced_actor_type": actor_type, "referenced_actor_id": "creator-1"}
            ]
        }
    }


def test_deal_creator_is_the_member_who_created_the_deal() -> None:
    assert deal_creator(_created_by("workspace-member")) == "creator-1"  # type: ignore[arg-type]


def test_deal_creator_ignores_an_api_token_and_a_missing_value() -> None:
    assert deal_creator(_created_by("api-token")) is None  # type: ignore[arg-type]
    assert deal_creator({}) is None


def test_project_mandate_maps_the_deal_rollup_and_connection_strength() -> None:
    params = {
        **_deal_params(seller_id="org-1", buyer_id=None),
        "last_interaction_at": _TOUCHED,
        "next_interaction_at": None,
        "last_interaction_subject": "Term sheet",
        "last_interaction_owner": "member-2",
        "connection_strength": "Strong",
    }

    record = project_mandate(params)  # type: ignore[arg-type]

    assert record.interaction_stats == CoreMandateStats(
        last_interaction_at=_TOUCHED,
        last_subject="Term sheet",
        last_owner_attio_id="member-2",
        connection_strength="Strong",
    )


def test_interaction_stats_map_the_rollup_onto_core_names() -> None:
    params = {
        **_person_params(email=[]),
        "first_interaction_at": _TOUCHED,
        "last_interaction_at": _TOUCHED,
        "next_interaction_at": None,
        "first_email_interaction_at": _TOUCHED,
        "last_email_interaction_at": _TOUCHED,
        "first_calendar_interaction_at": None,
        "last_calendar_interaction_at": None,
        "next_calendar_interaction_at": _TOUCHED,
        "last_interaction_channel": "Email",
        "last_interaction_subject": "Intro",
        "last_interaction_owner": "member-1",
        "strongest_connection_user": "member-3",
    }

    stats = project_interaction_stats(params)  # type: ignore[arg-type]

    assert stats == CoreInteractionStats(
        first_interaction_at=_TOUCHED,
        last_interaction_at=_TOUCHED,
        first_email_at=_TOUCHED,
        last_email_at=_TOUCHED,
        next_calendar_at=_TOUCHED,
        last_channel="email",
        last_subject="Intro",
        last_owner_attio_id="member-1",
        strongest_connection_attio_id="member-3",
    )


def test_interaction_channel_keeps_only_the_codes_core_accepts() -> None:
    params = _person_params(email=[])
    meeting = {**params, "last_interaction_channel": "Meeting"}
    other = {**params, "last_interaction_channel": "Phone"}

    assert project_interaction_stats(meeting).last_channel == "meeting"  # type: ignore[arg-type]
    assert project_interaction_stats(other).last_channel is None  # type: ignore[arg-type]


def test_project_mandate_carries_the_creator_for_the_owner_fallback() -> None:
    params = {**_deal_params(seller_id="org-1", buyer_id=None), "owner_attio_id": None}
    params["raw_attio"] = _created_by("workspace-member")

    record = project_mandate(params)  # type: ignore[arg-type]

    assert (record.owner_attio_id, record.creator_attio_id) == (None, "creator-1")


def _blank_params[T](
    fields: Iterable[str], lists: dict[str, list[str]], raw: AttioRecord | None = None
) -> T:
    """Every field empty, the title lists set, as the typed params dict the projection reads."""
    params: dict[str, str | list[str] | AttioRecord | None] = dict.fromkeys(fields)
    params.update(lists)
    params["raw_attio"] = raw if raw is not None else cast(AttioRecord, {})
    return cast(T, params)


def _raw(**slugs: list[AttioValueEntry]) -> AttioRecord:
    """A raw Attio record whose `values` hold each slug's entries, all active."""
    values: dict[str, list[AttioValueEntry]] = {
        slug: [AttioValueEntry(**entry, active_until=None) for entry in entries]
        for slug, entries in slugs.items()
    }
    return AttioRecord(values=values)


def test_project_organization_keeps_each_title_list_in_order() -> None:
    record = project_organization(
        _blank_params(
            OrganizationParams.__annotations__.keys(),
            {
                "domains": [],
                "type": ["VC", "PE"],
                "sector_focus": ["Fintech"],
                "stage_focus": ["Seed", "Series A"],
                "geographic_focus": ["MENA"],
                "categories": ["Data"],
            },
        )
    )

    assert record.types == ("VC", "PE")
    assert record.sector_focus == ("Fintech",)
    assert record.stage_focus == ("Seed", "Series A")
    assert record.geographic_focus == ("MENA",)
    assert record.categories == ("Data",)


def test_project_buyer_role_keeps_target_titles() -> None:
    record = project_buyer_role(
        _blank_params(
            BuyerRoleParams.__annotations__.keys(),
            {
                "target_region": ["MENA", "Africa"],
                "target_country": ["Egypt"],
            },
        )
    )

    assert record.target_regions == ("MENA", "Africa")
    assert record.target_countries == ("Egypt",)


def test_project_seller_role_keeps_sector_titles() -> None:
    record = project_seller_role(
        _blank_params(SellerRoleParams.__annotations__.keys(), {"sector": ["Retail", "Food"]})
    )

    assert record.sectors == ("Retail", "Food")


def test_empty_title_lists_project_to_empty_tuples() -> None:
    record = project_seller_role(
        _blank_params(SellerRoleParams.__annotations__.keys(), {"sector": []})
    )

    assert record.sectors == ()


def test_organization_reads_avatar_legacy_id_from_attio() -> None:
    record = project_organization(
        _blank_params(
            OrganizationParams.__annotations__.keys(),
            {
                "domains": [],
                "type": [],
                "sector_focus": [],
                "stage_focus": [],
                "geographic_focus": [],
                "categories": [],
            },
            raw=_raw(
                avatar_url=[{"value": "https://cdn.example/logo.png"}],
                legacy_attio_id=[{"value": "old-org-1"}],
            ),
        )
    )

    assert record.avatar_url == "https://cdn.example/logo.png"
    assert record.legacy_attio_id == "old-org-1"


def test_organization_without_those_attributes_is_null_and_not_test() -> None:
    record = project_organization(
        _blank_params(
            OrganizationParams.__annotations__.keys(),
            {
                "domains": [],
                "type": [],
                "sector_focus": [],
                "stage_focus": [],
                "geographic_focus": [],
                "categories": [],
            },
        )
    )

    assert record.avatar_url is None
    assert record.legacy_attio_id is None


def test_person_roles_are_the_role_titles_without_the_job_title_fallback() -> None:
    params = _person_params(email=[])
    params["raw_attio"] = _raw(
        role=[{"option": {"title": "Founder"}}, {"option": {"title": "LP"}}],
        job_title=[{"value": "CEO"}],
    )

    assert project_person(params).roles == ("Founder", "LP")


def test_person_reads_legacy_id_from_attio() -> None:
    params = _person_params(email=[])
    params["raw_attio"] = _raw(legacy_attio_id=[{"value": "old-person-1"}])

    record = project_person(params)

    assert record.legacy_attio_id == "old-person-1"


def test_person_without_those_attributes_has_no_roles_or_legacy_id() -> None:
    record = project_person(_person_params(email=[]))

    assert record.roles == ()
    assert record.legacy_attio_id is None


def test_mandate_reads_legacy_id_from_attio() -> None:
    params = _deal_params(seller_id=None, buyer_id=None)
    params["raw_attio"] = _raw(legacy_attio_id=[{"value": "old-deal-1"}])

    record = project_mandate(params)

    assert record.legacy_attio_id == "old-deal-1"


def test_buyer_role_legacy_entry_id_is_the_attribute_not_the_entry_id() -> None:
    params = {
        **_blank_params(
            BuyerRoleParams.__annotations__.keys(),
            {"target_region": [], "target_country": []},
            raw=_raw(legacy_entry_id=[{"value": "old-entry-9"}]),
        ),
        "legacy_entry_id": "current-entry",
    }

    record = project_buyer_role(params)

    assert record.attio_entry_id == "current-entry"
    assert record.legacy_entry_id == "old-entry-9"


def test_buyer_role_without_a_legacy_entry_attribute_is_null() -> None:
    params = {
        **_blank_params(
            BuyerRoleParams.__annotations__.keys(), {"target_region": [], "target_country": []}
        ),
        "legacy_entry_id": "current-entry",
    }

    record = project_buyer_role(params)

    assert record.legacy_entry_id is None


def test_seller_role_legacy_entry_id_is_the_attribute_not_the_entry_id() -> None:
    params = {
        **_blank_params(
            SellerRoleParams.__annotations__.keys(),
            {"sector": []},
            raw=_raw(legacy_entry_id=[{"value": "old-entry-7"}]),
        ),
        "legacy_entry_id": "current-entry",
    }

    record = project_seller_role(params)

    assert record.attio_entry_id == "current-entry"
    assert record.legacy_entry_id == "old-entry-7"


def test_seller_role_without_a_legacy_entry_attribute_is_null() -> None:
    params = {
        **_blank_params(SellerRoleParams.__annotations__.keys(), {"sector": []}),
        "legacy_entry_id": "current-entry",
    }

    record = project_seller_role(params)

    assert record.legacy_entry_id is None


def test_note_reads_legacy_note_id_from_attio() -> None:
    record = project_note(
        {
            "id": "note-1",
            "attio_id": "note-1",
            "organization_id": None,
            "person_id": None,
            "buyer_role_entry_id": None,
            "seller_role_entry_id": None,
            "note_type": None,
            "primary_role": None,
            "content": None,
            "created_at": None,
            "raw_attio": _raw(legacy_note_id=[{"value": "old-note-3"}]),
        }
    )

    assert record.legacy_note_id == "old-note-3"
