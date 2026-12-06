import { z } from 'zod';

/** Emitted when the Google connection changes, so every window reloads its meetings. */
export const CONNECTION_CHANGED_EVENT = 'calendar-connection-changed';

/** Mirrors `CalendarConnection` in src-tauri/src/calendar.rs. */
export const CalendarConnectionSchema = z.object({
  enabled: z.boolean(),
  connected: z.boolean(),
  status: z.enum(['connected', 'needs_attention', 'revoked']).nullable(),
  email: z.string().nullable(),
  issue: z.string().nullable(),
});
export type CalendarConnection = z.infer<typeof CalendarConnectionSchema>;

/** Mirrors `CalendarConnectError` in calendar.rs. */
export const CalendarConnectErrorSchema = z.object({
  code: z.enum(['no_account', 'connect_disabled', 'sign_in_required', 'server_error', 'network']),
  message: z.string().optional(),
});
export type CalendarConnectError = z.infer<typeof CalendarConnectErrorSchema>;

export function toConnectError(raw: unknown): CalendarConnectError {
  const parsed = CalendarConnectErrorSchema.safeParse(raw);
  return parsed.success ? parsed.data : { code: 'network', message: String(raw) };
}

export const CONNECT_ERROR_MESSAGES: Record<CalendarConnectError['code'], string> = {
  no_account: "Your account isn't set up for calendar access yet. Ask the tech team.",
  connect_disabled: "Calendar connection isn't available on this server yet.",
  sign_in_required: 'Sign in to continue.',
  server_error: "The Scribe server couldn't do that right now. Try again in a minute.",
  network: "Couldn't reach the Scribe server. Check your connection and try again.",
};

/** A grant Google stopped honouring needs the person to approve it again. */
export function needsRenewal(connection: CalendarConnection): boolean {
  return connection.status === 'needs_attention' || connection.status === 'revoked';
}
