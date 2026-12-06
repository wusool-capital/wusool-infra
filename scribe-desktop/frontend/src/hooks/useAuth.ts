import { useCallback, useEffect, useState } from 'react';
import { forgetUpcomingMeetings } from '@/lib/calendarMeetingTitle';
import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { z } from 'zod';

/** Emitted by src-tauri/src/auth.rs on sign-in, sign-out and an expired session. */
export const AUTH_CHANGED_EVENT = 'auth-changed';

export const AuthUserSchema = z.object({
  name: z.string().nullable(),
  email: z.string().email(),
});
export type AuthUser = z.infer<typeof AuthUserSchema>;

/** Mirrors `AuthError` in auth.rs. */
export const AuthErrorSchema = z.object({
  code: z.enum([
    'not_member',
    'google_failed',
    'expired',
    'timeout',
    'invalid_code',
    'network',
    'storage',
  ]),
  message: z.string().optional(),
});
export type AuthError = z.infer<typeof AuthErrorSchema>;

export function toAuthError(raw: unknown): AuthError {
  const parsed = AuthErrorSchema.safeParse(raw);
  return parsed.success ? parsed.data : { code: 'network', message: String(raw) };
}

type AuthState = { status: 'loading' } | { status: 'signed_out' } | { status: 'signed_in'; user: AuthUser };

export function useAuth(): {
  state: AuthState;
  signIn: () => Promise<AuthUser>;
  signOut: () => Promise<void>;
} {
  const [state, setState] = useState<AuthState>({ status: 'loading' });

  const apply = useCallback((raw: unknown) => {
    const parsed = AuthUserSchema.nullable().safeParse(raw);
    setState(parsed.success && parsed.data ? { status: 'signed_in', user: parsed.data } : { status: 'signed_out' });
  }, []);

  useEffect(() => {
    invoke('auth_status')
      .then(apply)
      .catch(() => setState({ status: 'signed_out' }));
    const unlisten = listen(AUTH_CHANGED_EVENT, ({ payload }) => {
      // Another person's meetings must never name this person's recordings.
      forgetUpcomingMeetings();
      apply(payload);
    });
    return () => {
      unlisten.then((fn) => fn());
    };
  }, [apply]);

  const signIn = useCallback(async () => {
    try {
      return AuthUserSchema.parse(await invoke('auth_sign_in'));
    } catch (error) {
      throw toAuthError(error);
    }
  }, []);

  const signOut = useCallback(async () => {
    await invoke('auth_sign_out');
  }, []);

  return { state, signIn, signOut };
}
