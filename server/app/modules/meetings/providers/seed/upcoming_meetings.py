"""Lets Scribe be tested end to end before Google Calendar exists. Development only."""

from datetime import datetime, timedelta

from app.modules.meetings.domain.upcoming_meeting import (
    AttendeeResponse,
    CalendarEventType,
    ConferenceProvider,
    MeetingAttendee,
    MeetingPerson,
    UpcomingMeeting,
)

_LAYLA = MeetingPerson(name="Layla Haddad", email="layla@example.com")
_OMAR = MeetingPerson(name="Omar Farouk", email="omar@example.com")


def _attendee(person: MeetingPerson, response: AttendeeResponse) -> MeetingAttendee:
    return MeetingAttendee(name=person.name, email=person.email, response=response, is_self=False)


def _floor_to_five_minutes(at: datetime) -> datetime:
    return at.replace(minute=at.minute - at.minute % 5, second=0, microsecond=0)


class SeedUpcomingMeetings:
    """Times are offsets from `now`, so there is always a live meeting and one starting soon."""

    async def upcoming(self, mailbox: str, now: datetime) -> list[UpcomingMeeting]:
        base = _floor_to_five_minutes(now)
        me = MeetingAttendee(
            name=None, email=mailbox, response=AttendeeResponse.ACCEPTED, is_self=True
        )
        organizer_me = MeetingPerson(name=None, email=mailbox)
        tomorrow = base + timedelta(days=1)
        return [
            UpcomingMeeting(
                id="seed-standup",
                title="Product standup",
                starts_at=base - timedelta(minutes=5),
                ends_at=base + timedelta(minutes=15),
                all_day=False,
                location=None,
                join_url="https://meet.google.com/abc-defg-hij",
                provider=ConferenceProvider.GOOGLE_MEET,
                organizer=_LAYLA,
                attendees=(
                    me,
                    _attendee(_LAYLA, AttendeeResponse.ACCEPTED),
                    _attendee(_OMAR, AttendeeResponse.ACCEPTED),
                    MeetingAttendee(
                        name=None,
                        email="design@example.com",
                        response=AttendeeResponse.TENTATIVE,
                        is_self=False,
                    ),
                ),
                description="Daily check-in. Blockers first, then demos.",
            ),
            UpcomingMeeting(
                id="seed-intro",
                title="Intro call with Northwind Capital",
                starts_at=base + timedelta(minutes=45),
                ends_at=base + timedelta(minutes=75),
                all_day=False,
                location=None,
                join_url="https://us02web.zoom.us/j/81234567890",
                provider=ConferenceProvider.ZOOM,
                organizer=organizer_me,
                attendees=(
                    me,
                    MeetingAttendee(
                        name="Sara Lindqvist",
                        email="sara@northwind.example",
                        response=AttendeeResponse.ACCEPTED,
                        is_self=False,
                    ),
                    MeetingAttendee(
                        name="Ahmed Saleh",
                        email="ahmed@northwind.example",
                        response=AttendeeResponse.NEEDS_ACTION,
                        is_self=False,
                    ),
                ),
                description=(
                    "First conversation about their Q1 fundraise.\nShare the deck beforehand."
                ),
            ),
            UpcomingMeeting(
                id="seed-review",
                title="Design review",
                starts_at=base + timedelta(hours=3),
                ends_at=base + timedelta(hours=4),
                all_day=False,
                location="Room 3B",
                join_url="https://teams.microsoft.com/l/meetup-join/seed",
                provider=ConferenceProvider.TEAMS,
                organizer=_OMAR,
                attendees=(
                    me,
                    _attendee(_OMAR, AttendeeResponse.ACCEPTED),
                    _attendee(_LAYLA, AttendeeResponse.DECLINED),
                ),
                description=None,
            ),
            UpcomingMeeting(
                id="seed-offsite",
                title="Team offsite",
                starts_at=tomorrow.replace(hour=0, minute=0),
                ends_at=tomorrow.replace(hour=0, minute=0) + timedelta(days=1),
                all_day=True,
                location="Dubai Design District",
                join_url=None,
                provider=None,
                organizer=_LAYLA,
                attendees=(me,),
                description=None,
            ),
            UpcomingMeeting(
                id="seed-pipeline",
                title="Pipeline review",
                starts_at=tomorrow + timedelta(hours=1),
                ends_at=tomorrow + timedelta(hours=2),
                all_day=False,
                location=None,
                join_url="https://meet.google.com/xyz-abcd-efg",
                provider=ConferenceProvider.GOOGLE_MEET,
                organizer=organizer_me,
                attendees=(me, _attendee(_OMAR, AttendeeResponse.ACCEPTED)),
                description=None,
            ),
            UpcomingMeeting(
                id="seed-partner",
                title="Partner sync, Gulf Ventures",
                starts_at=base + timedelta(days=3),
                ends_at=base + timedelta(days=3, minutes=45),
                all_day=False,
                location="Their office, DIFC",
                join_url=None,
                provider=None,
                organizer=MeetingPerson(name="Hana Al Mansoori", email="hana@gulf.example"),
                attendees=(
                    me,
                    MeetingAttendee(
                        name="Hana Al Mansoori",
                        email="hana@gulf.example",
                        response=AttendeeResponse.ACCEPTED,
                        is_self=False,
                    ),
                ),
                description=None,
            ),
            UpcomingMeeting(
                id="seed-focus",
                title="Focus time",
                starts_at=base + timedelta(hours=1, minutes=30),
                ends_at=base + timedelta(hours=2, minutes=30),
                all_day=False,
                location=None,
                join_url=None,
                provider=None,
                organizer=organizer_me,
                attendees=(me,),
                description=None,
                event_type=CalendarEventType.FOCUS_TIME,
                self_response=AttendeeResponse.ACCEPTED,
            ),
            UpcomingMeeting(
                id="seed-gym",
                title="Gym",
                starts_at=base + timedelta(hours=5),
                ends_at=base + timedelta(hours=6),
                all_day=False,
                location=None,
                join_url=None,
                provider=None,
                organizer=organizer_me,
                attendees=(me,),
                description=None,
                self_response=AttendeeResponse.ACCEPTED,
            ),
            UpcomingMeeting(
                id="seed-declined",
                title="Vendor demo",
                starts_at=tomorrow + timedelta(hours=3),
                ends_at=tomorrow + timedelta(hours=4),
                all_day=False,
                location=None,
                join_url="https://us02web.zoom.us/j/89900011122",
                provider=ConferenceProvider.ZOOM,
                organizer=MeetingPerson(name="Vendor", email="sales@vendor.example"),
                attendees=(
                    MeetingAttendee(
                        name=None, email=mailbox, response=AttendeeResponse.DECLINED, is_self=True
                    ),
                    MeetingAttendee(
                        name="Vendor",
                        email="sales@vendor.example",
                        response=AttendeeResponse.ACCEPTED,
                        is_self=False,
                    ),
                ),
                description=None,
                self_response=AttendeeResponse.DECLINED,
            ),
        ]
