import { describe, expect, test } from 'bun:test';
import {
  CalendarConnectionSchema,
  needsRenewal,
  toConnectError,
} from '../../src/lib/calendarConnection';

describe('calendar connection payloads from calendar.rs', () => {
  test('reads a connected view and a not-connected one', () => {
    const connected = CalendarConnectionSchema.parse({
      enabled: true,
      connected: true,
      status: 'connected',
      email: 'jules@wusoolcapital.com',
      issue: null,
    });
    expect(connected.connected).toBe(true);
    expect(needsRenewal(connected)).toBe(false);

    const none = CalendarConnectionSchema.parse({
      enabled: true,
      connected: false,
      status: null,
      email: null,
      issue: null,
    });
    expect(none.status).toBeNull();
  });

  test('a grant Google stopped honouring needs renewing', () => {
    const view = CalendarConnectionSchema.parse({
      enabled: true,
      connected: true,
      status: 'needs_attention',
      email: 'jules@wusoolcapital.com',
      issue: 'invalid_grant',
    });
    expect(needsRenewal(view)).toBe(true);
  });

  test('rejects an unknown status', () => {
    expect(
      CalendarConnectionSchema.safeParse({
        enabled: true,
        connected: true,
        status: 'pending',
        email: null,
        issue: null,
      }).success
    ).toBe(false);
  });

  test('reads error codes and falls back to a network error', () => {
    expect(toConnectError({ code: 'no_account' })).toEqual({ code: 'no_account' });
    expect(toConnectError('boom')).toEqual({ code: 'network', message: 'boom' });
  });
});
