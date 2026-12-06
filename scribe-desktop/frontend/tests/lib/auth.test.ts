import { describe, expect, mock, test } from 'bun:test';

mock.module('@tauri-apps/api/core', () => ({ invoke: async () => null }));
mock.module('@tauri-apps/api/event', () => ({ listen: async () => () => {} }));

const { AuthUserSchema, toAuthError } = await import('../../src/hooks/useAuth');

describe('auth payloads from auth.rs', () => {
  test('accepts the signed-in person, with or without a name', () => {
    expect(AuthUserSchema.parse({ name: 'Layla Haddad', email: 'layla@example.com' }).email).toBe('layla@example.com');
    expect(AuthUserSchema.parse({ name: null, email: 'you@example.com' }).name).toBeNull();
  });

  test('reads AuthError codes and falls back to a network error for anything else', () => {
    expect(toAuthError({ code: 'not_member' })).toEqual({ code: 'not_member' });
    expect(toAuthError({ code: 'network', message: 'offline' })).toEqual({ code: 'network', message: 'offline' });
    expect(toAuthError('boom')).toEqual({ code: 'network', message: 'boom' });
  });
});
