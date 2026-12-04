from app.modules.identity.config import IdentitySettings
from app.modules.identity.domain.emails import email_aliases

TEAM = ("wusoolcapital.com", "dopaminecap.com")


def test_a_team_address_also_matches_the_same_name_at_the_other_domain() -> None:
    assert email_aliases("Jules@WusoolCapital.com", TEAM) == (
        "jules@wusoolcapital.com",
        "jules@dopaminecap.com",
    )
    assert email_aliases("jules@dopaminecap.com", TEAM) == (
        "jules@dopaminecap.com",
        "jules@wusoolcapital.com",
    )


def test_an_outside_address_has_no_aliases() -> None:
    assert email_aliases("rania@alpha.com", TEAM) == ("rania@alpha.com",)
    assert email_aliases("not-an-email", TEAM) == ("not-an-email",)


def test_no_team_domains_means_no_aliases() -> None:
    assert email_aliases("jules@wusoolcapital.com", ()) == ("jules@wusoolcapital.com",)


def test_the_setting_is_lowercased_and_split_into_domains() -> None:
    settings = IdentitySettings(
        database_url="postgresql://u:p@localhost/db", engine_email_domains=" A.com  B.com "
    )

    assert settings.email_domains == ("a.com", "b.com")
