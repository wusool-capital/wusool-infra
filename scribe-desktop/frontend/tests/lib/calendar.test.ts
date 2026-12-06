import { describe, expect, test } from 'bun:test';
import {
  detectProvider,
  groupByDay,
  meetingPhase,
  nextMeeting,
  recencyLabel,
  todayAgenda,
  attendeeSummary,
  relativeStartLabel,
} from '../../src/lib/calendar';
import {
  CalendarEventSchema,
  UpcomingMeetingsResultSchema,
  type CalendarEvent,
} from '../../src/types/calendar';

const now = new Date(2026, 11, 3, 23, 30);

function event(id: string, start: Date, minutes: number, extra: Partial<CalendarEvent> = {}): CalendarEvent {
  return {
    id,
    title: id,
    start,
    end: new Date(start.getTime() + minutes * 60_000),
    isAllDay: false,
    location: null,
    joinUrl: null,
    provider: null,
    organizer: null,
    attendees: [],
    description: null,
    eventType: 'default',
    ...extra,
  };
}

describe('meetingPhase', () => {
  test('classifies live, soon, later and ended meetings', () => {
    expect(meetingPhase(event('live', new Date(2026, 11, 3, 23, 0), 60), now)).toBe('live');
    expect(meetingPhase(event('soon', new Date(2026, 11, 3, 23, 35), 30), now)).toBe('starting_soon');
    expect(meetingPhase(event('later', new Date(2026, 11, 3, 23, 50), 30), now)).toBe('later');
    expect(meetingPhase(event('ended', new Date(2026, 11, 3, 22, 0), 30), now)).toBe('ended');
  });
});

describe('groupByDay', () => {
  test('splits across midnight, drops ended meetings and sorts by start', () => {
    const groups = groupByDay(
      [
        event('tomorrow', new Date(2026, 11, 4, 0, 15), 30),
        event('ended', new Date(2026, 11, 3, 9, 0), 30),
        event('tonight', new Date(2026, 11, 3, 23, 45), 30),
        event('later-this-week', new Date(2026, 11, 6, 10, 0), 30),
      ],
      now
    );
    expect(groups.map((g) => g.label)).toEqual(['Today', 'Tomorrow', 'Sunday']);
    expect(groups[0].meetings.map((m) => m.id)).toEqual(['tonight']);
  });

  test('keeps a meeting that started yesterday under Today while it runs', () => {
    const justAfterMidnight = new Date(2026, 11, 4, 0, 10);
    const groups = groupByDay([event('late', new Date(2026, 11, 3, 23, 30), 60)], justAfterMidnight);
    expect(groups[0].label).toBe('Today');
  });
});

describe('nextMeeting', () => {
  test('prefers the live meeting and skips all-day events', () => {
    const live = event('live', new Date(2026, 11, 3, 23, 0), 60);
    const allDay = event('all-day', new Date(2026, 11, 3, 0, 0), 24 * 60, { isAllDay: true });
    expect(nextMeeting([allDay, live], now)?.id).toBe('live');
  });

  test('returns nothing when the next meeting is not today', () => {
    expect(nextMeeting([event('tomorrow', new Date(2026, 11, 4, 9, 0), 30)], now)).toBeNull();
  });
});

describe('relativeStartLabel', () => {
  test('describes how soon a meeting starts', () => {
    expect(relativeStartLabel(event('live', new Date(2026, 11, 3, 23, 0), 60), now)).toBe('Now');
    expect(relativeStartLabel(event('soon', new Date(2026, 11, 3, 23, 42), 30), now)).toBe('In 12 min');
    expect(relativeStartLabel(event('tomorrow', new Date(2026, 11, 4, 9, 0), 30), now)).toBe('Tomorrow');
  });
});

describe('detectProvider', () => {
  test('recognises the common conference hosts', () => {
    expect(detectProvider('https://meet.google.com/abc-defg-hij')).toBe('google_meet');
    expect(detectProvider('https://us02web.zoom.us/j/1')).toBe('zoom');
    expect(detectProvider('https://teams.microsoft.com/l/meetup-join/x')).toBe('teams');
    expect(detectProvider('https://whereby.com/room')).toBe('other');
    expect(detectProvider('not a url')).toBeNull();
    expect(detectProvider(null)).toBeNull();
  });
});

describe('recencyLabel', () => {
  test('buckets past notes', () => {
    expect(recencyLabel(new Date(2026, 11, 3, 8, 0), now)).toBe('Today');
    expect(recencyLabel(new Date(2026, 11, 2, 8, 0), now)).toBe('Yesterday');
    expect(recencyLabel(new Date(2026, 10, 30, 8, 0), now)).toBe('This week');
    expect(recencyLabel(new Date(2026, 10, 1, 8, 0), now)).toBe('Earlier');
  });
});

describe('CalendarEventSchema', () => {
  const valid = {
    id: 'a',
    title: 'Sync',
    start: '2026-12-03T10:00:00Z',
    end: '2026-12-03T10:30:00Z',
    isAllDay: false,
    location: null,
    joinUrl: 'https://meet.google.com/abc',
    provider: 'google_meet',
    organizer: null,
    attendees: [],
    description: null,
  };

  test('parses ISO strings into dates', () => {
    expect(CalendarEventSchema.parse(valid).start).toBeInstanceOf(Date);
  });

  test('rejects a bad join link, an unknown provider and an end before start', () => {
    expect(CalendarEventSchema.safeParse({ ...valid, joinUrl: 'meet' }).success).toBe(false);
    expect(CalendarEventSchema.safeParse({ ...valid, provider: 'webex' }).success).toBe(false);
    expect(CalendarEventSchema.safeParse({ ...valid, end: '2026-12-03T09:00:00Z' }).success).toBe(false);
  });
});

describe('todayAgenda', () => {
  const evening = new Date(2026, 11, 3, 18, 0);
  const at = (h: number, m = 0, day = 3) => new Date(2026, 11, day, h, m);

  test('lists the next three timed meetings today and counts the rest', () => {
    const agenda = todayAgenda(
      [
        event('ended', at(9), 30),
        event('live', at(17, 50), 30),
        event('a', at(19), 30),
        event('b', at(20), 30),
        event('c', at(21), 30),
        event('all-day', at(0), 24 * 60, { isAllDay: true }),
        event('tomorrow', at(9, 0, 4), 30),
      ],
      evening
    );
    expect(agenda.meetings.map((m) => m.id)).toEqual(['live', 'a', 'b']);
    expect(agenda.moreToday).toBe(1);
    expect(agenda.nextLater?.id).toBe('tomorrow');
  });

  test('is empty today but still names the next meeting', () => {
    const agenda = todayAgenda([event('tomorrow', at(9, 0, 4), 30)], evening);
    expect(agenda.meetings).toEqual([]);
    expect(agenda.moreToday).toBe(0);
    expect(agenda.nextLater?.id).toBe('tomorrow');
  });
});

describe('attendeeSummary', () => {
  test('names everyone else by full name, skipping you and declines', () => {
    const person = (name: string, extra: Partial<CalendarEvent['attendees'][number]> = {}) => ({
      name,
      email: `${name.toLowerCase().replace(' ', '.')}@example.com`,
      response: 'accepted' as const,
      isSelf: false,
      ...extra,
    });
    expect(
      attendeeSummary([
        person('You', { isSelf: true }),
        person('Layla Haddad'),
        person('Omar Farouk'),
        person('Sara Lindqvist'),
        person('Ahmed Saleh', { response: 'declined' }),
      ])
    ).toBe('Layla Haddad, Omar Farouk, Sara Lindqvist');
  });

  test('counts the people past the limit', () => {
    const many = Array.from({ length: 10 }, (_, i) => ({
      name: `Person ${i}`,
      email: `p${i}@example.com`,
      response: 'accepted' as const,
      isSelf: false,
    }));
    expect(attendeeSummary(many)).toEndWith('Person 7 +2 more');
  });
});

describe('UpcomingMeetingsResultSchema', () => {
  test('accepts what the get_upcoming_meetings command returns', () => {
    const fromRust = {
      status: 'connected',
      meetings: [
        {
          id: 'seed-standup',
          title: 'Product standup',
          start: '2026-12-03T13:00:00Z',
          end: '2026-12-03T13:20:00Z',
          isAllDay: false,
          location: null,
          joinUrl: 'https://meet.google.com/abc-defg-hij',
          provider: 'google_meet',
          organizer: { name: 'Layla Haddad', email: 'layla@example.com' },
          attendees: [{ name: null, email: 'you@example.com', response: 'accepted', isSelf: true }],
          description: null,
        },
      ],
    };
    const parsed = UpcomingMeetingsResultSchema.parse(fromRust);
    expect(parsed.status).toBe('connected');
    expect(parsed.status === 'connected' && parsed.meetings[0].start).toBeInstanceOf(Date);
    expect(UpcomingMeetingsResultSchema.parse({ status: 'not_connected' }).status).toBe('not_connected');
  });
});
