import { eventKind, type Kind } from '@/lib/calendarKinds';
import { getUpcomingMeetings } from '@/services/calendarService';
import type { CalendarEvent } from '@/types/calendar';

// A recording started a little early still belongs to the meeting about to begin.
const STARTING_SOON_MS = 10 * 60_000;
const CACHE_MAX_AGE_MS = 5 * 60_000;
const FETCH_TIMEOUT_MS = 2_000;
const MEETING_KINDS: ReadonlySet<Kind> = new Set<Kind>(['with_others', 'call_link']);

// Only real meetings: a personal block or a declined invite would mislabel the recording.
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

// Kept warm by the home screen so starting a recording rarely needs the network.
export function rememberUpcomingMeetings(events: CalendarEvent[], at: number = Date.now()): void {
  cached = { events, at };
}

export function forgetUpcomingMeetings(): void {
  cached = null;
}

async function freshMeetings(now: number): Promise<CalendarEvent[]> {
  if (cached && now - cached.at <= CACHE_MAX_AGE_MS) return cached.events;
  // Starting a recording must not wait long on the server.
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<'timeout'>((resolve) => {
    timer = setTimeout(() => resolve('timeout'), FETCH_TIMEOUT_MS);
  });
  const result = await Promise.race([getUpcomingMeetings().catch(() => 'failed' as const), timeout]);
  clearTimeout(timer);
  if (result === 'timeout' || result === 'failed') return cached?.events ?? [];
  if (result.status !== 'connected') {
    // Signed out or disconnected: an older list may belong to someone else.
    forgetUpcomingMeetings();
    return [];
  }
  rememberUpcomingMeetings(result.meetings, now);
  return result.meetings;
}

// Never throws: a missing calendar must not stop a recording from starting.
export async function currentCalendarMeetingTitle(now: Date = new Date()): Promise<string | null> {
  try {
    return calendarTitleFor(await freshMeetings(now.getTime()), now);
  } catch {
    return null;
  }
}
