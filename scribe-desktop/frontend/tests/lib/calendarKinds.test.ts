import { describe, expect, test } from 'bun:test';
import { DEFAULT_KINDS, countByKind, eventKind, visibleMeetings } from '../../src/lib/calendarKinds';
import { parseCalendarPreferences } from '../../src/lib/calendarPreferences';
import { CalendarEventSchema, type CalendarEvent } from '../../src/types/calendar';

const now = new Date(2026, 11, 6, 9, 0);
const other = { name: 'Omar', email: 'omar@example.com', response: 'accepted' as const, isSelf: false };
const me = { name: null, email: 'me@example.com', response: 'accepted' as const, isSelf: true };

function event(id: string, extra: Partial<CalendarEvent> = {}): CalendarEvent {
  const start = new Date(now.getTime() + 60 * 60_000);
  return {
    id,
    title: id,
    start,
    end: new Date(start.getTime() + 30 * 60_000),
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

describe('eventKind', () => {
  test('a declined meeting is declined, before anything else', () => {
    expect(eventKind(event('d', { attendees: [me, other], selfResponse: 'declined' }))).toBe('declined');
  });

  test("Google's special types win over all-day and attendees", () => {
    expect(eventKind(event('w', { eventType: 'working_location' }))).toBe('working_location');
    expect(eventKind(event('o', { eventType: 'out_of_office', isAllDay: true }))).toBe('out_of_office');
  });

  test('people, then a call link, then just you', () => {
    expect(eventKind(event('p', { attendees: [me, other] }))).toBe('with_others');
    expect(eventKind(event('l', { attendees: [me], joinUrl: 'https://meet.google.com/abc' }))).toBe('call_link');
    expect(eventKind(event('g', { attendees: [me] }))).toBe('just_you');
    expect(eventKind(event('a', { isAllDay: true }))).toBe('all_day');
  });
});

describe('visibleMeetings and countByKind', () => {
  const events = [
    event('meeting', { attendees: [me, other] }),
    event('gym', { attendees: [me] }),
    event('focus', { eventType: 'focus_time' }),
    event('later', { attendees: [other], start: new Date(now.getTime() + 8 * 86_400_000), end: new Date(now.getTime() + 8 * 86_400_000 + 60_000) }),
  ];

  test('the defaults show meetings and hide solo blocks and focus time', () => {
    expect(visibleMeetings(events, DEFAULT_KINDS).map((e) => e.id)).toEqual(['meeting', 'later']);
  });

  test('counts only the next 7 days', () => {
    const counts = countByKind(events, now);
    expect([counts.with_others, counts.just_you, counts.focus_time]).toEqual([1, 1, 1]);
  });
});

describe('calendar preferences', () => {
  test('the old all-day switch carries over into kinds', () => {
    const prefs = parseCalendarPreferences(JSON.stringify({ startNotesOnJoin: false, showAllDayEvents: false }));
    expect(prefs.startNotesOnJoin).toBe(false);
    expect(prefs.kinds.all_day).toBe(false);
    expect(prefs.kinds.with_others).toBe(true);
  });

  test('missing preferences use the defaults', () => {
    expect(parseCalendarPreferences(null).kinds).toEqual(DEFAULT_KINDS);
  });
});

describe('event kind fields from the server', () => {
  test('an older server without them reads as a plain event', () => {
    const parsed = CalendarEventSchema.parse({
      id: 'a',
      title: 'Sync',
      start: '2026-12-06T10:00:00Z',
      end: '2026-12-06T10:30:00Z',
      isAllDay: false,
      location: null,
      joinUrl: null,
      provider: null,
      organizer: null,
      attendees: [],
      description: null,
    });
    expect(parsed.eventType).toBe('default');
    expect(parsed.selfResponse).toBeUndefined();
  });
});
