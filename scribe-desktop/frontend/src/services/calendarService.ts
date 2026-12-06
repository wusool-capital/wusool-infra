import { invoke } from '@tauri-apps/api/core';
import { z } from 'zod';
import {
  CalendarEventSchema,
  type CalendarEvent,
  type UpcomingMeetingsResult,
} from '@/types/calendar';

// Each meeting is checked on its own, so one malformed event can't hide the rest of the day.
const RawResultSchema = z.discriminatedUnion('status', [
  z.object({ status: z.literal('connected'), meetings: z.array(z.unknown()) }),
  z.object({ status: z.literal('not_connected') }),
  z.object({ status: z.literal('sign_in_required') }),
]);

/** All-day events arrive as UTC midnights; they mean calendar dates, so pin them to local midnight. */
export function toLocalAllDay(event: CalendarEvent): CalendarEvent {
  if (!event.isAllDay) return event;
  const localMidnight = (at: Date) => new Date(at.getUTCFullYear(), at.getUTCMonth(), at.getUTCDate());
  return { ...event, start: localMidnight(event.start), end: localMidnight(event.end) };
}

export function parseUpcomingMeetings(raw: unknown): UpcomingMeetingsResult {
  const result = RawResultSchema.parse(raw);
  if (result.status !== 'connected') return result;
  const meetings: CalendarEvent[] = [];
  for (const item of result.meetings) {
    const parsed = CalendarEventSchema.safeParse(item);
    if (parsed.success) meetings.push(toLocalAllDay(parsed.data));
    else console.warn('[calendar] skipped a malformed meeting:', parsed.error.issues);
  }
  return { status: 'connected', meetings };
}

/** Upcoming meetings from the Scribe server (GET /desktop/calendar/upcoming), via the Rust core. */
export async function getUpcomingMeetings(): Promise<UpcomingMeetingsResult> {
  return parseUpcomingMeetings(await invoke('get_upcoming_meetings'));
}
