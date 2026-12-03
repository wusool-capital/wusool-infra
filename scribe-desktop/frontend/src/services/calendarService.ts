import { atDayOffset } from '@/lib/calendar';
import { UpcomingMeetingsResponseSchema, type UpcomingMeetingsResult } from '@/types/calendar';

/**
 * Upcoming meetings for the signed-in person.
 *
 * The server endpoint and Google sign-in (AZM-213) are not built yet. Until they are, development
 * builds show sample meetings and release builds report "not connected", so no made-up meeting
 * ever reaches a real user. Wiring the endpoint replaces only this function.
 */
export async function getUpcomingMeetings(now: Date = new Date()): Promise<UpcomingMeetingsResult> {
  if (process.env.NODE_ENV !== 'development') return { status: 'not_connected' };
  const response = UpcomingMeetingsResponseSchema.parse(sampleResponse(now));
  return { status: 'connected', meetings: response.meetings };
}

function minutesFrom(now: Date, minutes: number): string {
  return new Date(now.getTime() + minutes * 60_000).toISOString();
}

const me = { name: 'You', email: 'you@example.com', response: 'accepted', isSelf: true };

function sampleResponse(now: Date): unknown {
  return {
    meetings: [
      {
        id: 'sample-standup',
        title: 'Product standup',
        start: minutesFrom(now, -5),
        end: minutesFrom(now, 10),
        isAllDay: false,
        location: null,
        joinUrl: 'https://meet.google.com/abc-defg-hij',
        provider: 'google_meet',
        organizer: { name: 'Layla Haddad', email: 'layla@example.com' },
        attendees: [
          me,
          { name: 'Layla Haddad', email: 'layla@example.com', response: 'accepted', isSelf: false },
          { name: 'Omar Farouk', email: 'omar@example.com', response: 'accepted', isSelf: false },
          { name: null, email: 'design@example.com', response: 'tentative', isSelf: false },
        ],
        description: 'Daily check-in. Blockers first, then demos.',
      },
      {
        id: 'sample-intro',
        title: 'Intro call with Northwind Capital',
        start: minutesFrom(now, 45),
        end: minutesFrom(now, 75),
        isAllDay: false,
        location: null,
        joinUrl: 'https://us02web.zoom.us/j/81234567890',
        provider: 'zoom',
        organizer: { name: 'You', email: 'you@example.com' },
        attendees: [
          me,
          { name: 'Sara Lindqvist', email: 'sara@northwind.example', response: 'accepted', isSelf: false },
          { name: 'Ahmed Saleh', email: 'ahmed@northwind.example', response: 'needs_action', isSelf: false },
        ],
        description: 'First conversation about their Q1 fundraise.\nShare the deck beforehand.',
      },
      {
        id: 'sample-review',
        title: 'Design review',
        start: minutesFrom(now, 180),
        end: minutesFrom(now, 240),
        isAllDay: false,
        location: 'Room 3B',
        joinUrl: 'https://teams.microsoft.com/l/meetup-join/sample',
        provider: 'teams',
        organizer: { name: 'Omar Farouk', email: 'omar@example.com' },
        attendees: [
          me,
          { name: 'Omar Farouk', email: 'omar@example.com', response: 'accepted', isSelf: false },
          { name: 'Layla Haddad', email: 'layla@example.com', response: 'declined', isSelf: false },
        ],
        description: null,
      },
      {
        id: 'sample-offsite',
        title: 'Team offsite',
        start: atDayOffset(now, 1, 0).toISOString(),
        end: atDayOffset(now, 2, 0).toISOString(),
        isAllDay: true,
        location: 'Dubai Design District',
        joinUrl: null,
        provider: null,
        organizer: { name: 'Layla Haddad', email: 'layla@example.com' },
        attendees: [me],
        description: null,
      },
      {
        id: 'sample-pipeline',
        title: 'Pipeline review',
        start: atDayOffset(now, 1, 10).toISOString(),
        end: atDayOffset(now, 1, 11).toISOString(),
        isAllDay: false,
        location: null,
        joinUrl: 'https://meet.google.com/xyz-abcd-efg',
        provider: 'google_meet',
        organizer: { name: 'You', email: 'you@example.com' },
        attendees: [
          me,
          { name: 'Omar Farouk', email: 'omar@example.com', response: 'accepted', isSelf: false },
        ],
        description: null,
      },
      {
        id: 'sample-partner',
        title: 'Partner sync — Gulf Ventures',
        start: atDayOffset(now, 3, 14, 30).toISOString(),
        end: atDayOffset(now, 3, 15, 15).toISOString(),
        isAllDay: false,
        location: 'Their office, DIFC',
        joinUrl: null,
        provider: null,
        organizer: { name: 'Hana Al Mansoori', email: 'hana@gulf.example' },
        attendees: [
          me,
          { name: 'Hana Al Mansoori', email: 'hana@gulf.example', response: 'accepted', isSelf: false },
        ],
        description: null,
      },
    ],
  };
}
