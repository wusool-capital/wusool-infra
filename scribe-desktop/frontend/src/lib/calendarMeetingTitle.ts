import { eventKind, type Kind } from '@/lib/calendarKinds';
import { getUpcomingMeetings } from '@/services/calendarService';
import type { CalendarEvent } from '@/types/calendar';

// A recording started a little early still belongs to the meeting about to begin.
const STARTING_SOON_MS = 10 * 60_000;
const CACHE_MAX_AGE_MS = 5 * 60_000;
const FETCH_TIMEOUT_MS = 2_000;
const MEETING_KINDS: ReadonlySet<Kind> = new Set<Kind>(['with_others', 'call_link']);

/** The calendar meeting a recording started now belongs to, or null. */
export function calendarTitleFor(events: CalendarEvent[], now: Date): string | null {
  const at = now.getTime();
  const meetings = events.filter(
    (event) => MEETING_KINDS.has(eventKind(event)) && event.end.getTime() > at && event.title.trim()
  );
  const live = meetings
    .filter((event) => event.start.getTime() <= at)
    .sort((a, b) => b.start.getTime() - a.start.getTime());
  const soon = meetings
    .filter((event) => event.start.getTime() > at && event.start.getTime() - at <= STARTING_SOON_MS)
    .sort((a, b) => a.start.getTime() - b.start.getTime());
  return (live[0] ?? soon[0])?.title.trim() ?? null;
}

let cached: { events: CalendarEvent[]; at: number } | null = null;

/** Called whenever the app loads meetings, so starting a recording rarely needs the network. */
export function rememberUpcomingMeetings(events: CalendarEvent[], at: number = Date.now()): void {
  cached = { events, at };
}

export function forgetUpcomingMeetings(): void {
  cached = null;
}

async function freshMeetings(now: number): Promise<CalendarEvent[]> {
  if (cached && now - cached.at <= CACHE_MAX_AGE_MS) return cached.events;
  // Starting a recording must not wait long on the server.
  const timeout = new Promise<null>((resolve) => setTimeout(() => resolve(null), FETCH_TIMEOUT_MS));
  const result = await Promise.race([getUpcomingMeetings().catch(() => null), timeout]);
  if (result?.status !== 'connected') return cached?.events ?? [];
  rememberUpcomingMeetings(result.meetings, now);
  return result.meetings;
}

/** The title of the meeting happening now, from the calendar, or null when there isn't one. */
export async function currentCalendarMeetingTitle(now: Date = new Date()): Promise<string | null> {
  try {
    return calendarTitleFor(await freshMeetings(now.getTime()), now);
  } catch {
    return null;
  }
}
