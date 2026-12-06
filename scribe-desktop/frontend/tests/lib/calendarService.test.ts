import { describe, expect, mock, test } from 'bun:test';

mock.module('@tauri-apps/api/core', () => ({ invoke: async () => null }));

const { parseUpcomingMeetings } = await import('../../src/services/calendarService');

const meeting = (overrides: Record<string, unknown> = {}) => ({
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
  ...overrides,
});

describe('parseUpcomingMeetings', () => {
  test('keeps the good meetings when one is malformed', () => {
    const result = parseUpcomingMeetings({
      status: 'connected',
      meetings: [meeting(), meeting({ id: 'bad', joinUrl: 'not a url' }), meeting({ id: 'b' })],
    });
    expect(result.status === 'connected' && result.meetings.map((m) => m.id)).toEqual(['a', 'b']);
  });

  test('pins an all-day event to local midnight of its date', () => {
    const result = parseUpcomingMeetings({
      status: 'connected',
      meetings: [meeting({ isAllDay: true, start: '2026-12-04T00:00:00Z', end: '2026-12-05T00:00:00Z' })],
    });
    const start = result.status === 'connected' ? result.meetings[0].start : null;
    expect([start?.getFullYear(), start?.getMonth(), start?.getDate(), start?.getHours()]).toEqual([2026, 11, 4, 0]);
  });

  test('passes not connected and sign-in required through', () => {
    expect(parseUpcomingMeetings({ status: 'not_connected' })).toEqual({ status: 'not_connected' });
    expect(parseUpcomingMeetings({ status: 'sign_in_required' })).toEqual({ status: 'sign_in_required' });
  });

  test('rejects a response that is not the expected envelope', () => {
    expect(() => parseUpcomingMeetings({ status: 'connected' })).toThrow();
  });
});
