import { beforeEach, describe, expect, mock, test } from 'bun:test';

let serverMeetings: unknown[] = [];
let notConnected = false;
mock.module('@tauri-apps/api/core', () => ({
  invoke: async () => (notConnected ? { status: 'not_connected' } : { status: 'connected', meetings: serverMeetings }),
}));

const { calendarTitleFor, currentCalendarMeetingTitle, forgetUpcomingMeetings, rememberUpcomingMeetings } =
  await import('../../src/lib/calendarMeetingTitle');
import type { CalendarEvent } from '../../src/types/calendar';

const now = new Date(2026, 11, 6, 14, 0);
const minutes = (m: number) => new Date(now.getTime() + m * 60_000);
const other = { name: 'Rana', email: 'rana@example.com', response: 'accepted' as const, isSelf: false };

function event(title: string, startIn: number, length: number, extra: Partial<CalendarEvent> = {}): CalendarEvent {
  return {
    id: title,
    title,
    start: minutes(startIn),
    end: minutes(startIn + length),
    isAllDay: false,
    location: null,
    joinUrl: null,
    provider: null,
    organizer: null,
    attendees: [other],
    description: null,
    eventType: 'default',
    selfResponse: 'accepted',
    ...extra,
  };
}

describe('calendarTitleFor', () => {
  test('names the recording after the meeting on now', () => {
    expect(calendarTitleFor([event('Weekly Engineering Catchup', -5, 60)], now)).toBe('Weekly Engineering Catchup');
  });

  test('prefers the most recently started live meeting over one starting soon', () => {
    const events = [event('Standup', -30, 45), event('Design review', -2, 30), event('Intro call', 5, 30)];
    expect(calendarTitleFor(events, now)).toBe('Design review');
  });

  test('takes a meeting starting within 10 minutes, but not later', () => {
    expect(calendarTitleFor([event('Intro call', 8, 30)], now)).toBe('Intro call');
    expect(calendarTitleFor([event('Later call', 15, 30)], now)).toBeNull();
  });

  test('ignores declined meetings, personal blocks, all-day and special events', () => {
    const events = [
      event('Declined', -5, 60, { selfResponse: 'declined' }),
      event('Gym', -5, 60, { attendees: [] }),
      event('Offsite', -600, 1440, { isAllDay: true }),
      event('Focus', -5, 60, { eventType: 'focus_time' }),
      event('Ended', -90, 30),
    ];
    expect(calendarTitleFor(events, now)).toBeNull();
  });

  test('counts a solo event with a call link as a meeting', () => {
    expect(calendarTitleFor([event('Prep call', -1, 30, { attendees: [], joinUrl: 'https://meet.google.com/x' })], now)).toBe(
      'Prep call'
    );
  });
});

describe('currentCalendarMeetingTitle', () => {
  beforeEach(() => forgetUpcomingMeetings());

  test('uses the meetings the app already loaded', async () => {
    rememberUpcomingMeetings([event('Cached meeting', -5, 60)], now.getTime());
    serverMeetings = [];
    expect(await currentCalendarMeetingTitle(now)).toBe('Cached meeting');
  });

  test('fetches when nothing fresh is cached', async () => {
    serverMeetings = [
      {
        id: 'f',
        title: 'Fetched meeting',
        start: minutes(-5).toISOString(),
        end: minutes(55).toISOString(),
        isAllDay: false,
        location: null,
        joinUrl: 'https://meet.google.com/abc',
        provider: 'google_meet',
        organizer: null,
        attendees: [],
        description: null,
      },
    ];
    expect(await currentCalendarMeetingTitle(now)).toBe('Fetched meeting');
  });
});

describe('when the calendar is no longer connected', () => {
  test('drops an older cached list instead of reusing it', async () => {
    forgetUpcomingMeetings();
    rememberUpcomingMeetings([event('Someone else\'s meeting', -5, 60)], now.getTime() - 10 * 60_000);
    notConnected = true;
    expect(await currentCalendarMeetingTitle(now)).toBeNull();
    notConnected = false;
    serverMeetings = [];
    expect(await currentCalendarMeetingTitle(now)).toBeNull();
  });
});
