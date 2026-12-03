import { describe, expect, test } from 'bun:test';
import {
  detectProvider,
  groupByDay,
  meetingPhase,
  nextMeeting,
  recencyLabel,
  relativeStartLabel,
} from '../../src/lib/calendar';
import { CalendarEventSchema, type CalendarEvent } from '../../src/types/calendar';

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
