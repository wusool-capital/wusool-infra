import {
  addDays,
  differenceInCalendarDays,
  differenceInMinutes,
  format,
  isSameDay,
  startOfDay,
} from 'date-fns';
import type { CalendarEvent, ConferenceProvider } from '@/types/calendar';

/** Minutes before the start when a meeting counts as "starting soon" and Join is promoted. */
export const STARTING_SOON_MINUTES = 10;

export type MeetingPhase = 'live' | 'starting_soon' | 'later' | 'ended';

export interface MeetingDayGroup {
  key: string;
  label: string;
  meetings: CalendarEvent[];
}

export function meetingPhase(event: CalendarEvent, now: Date): MeetingPhase {
  if (event.end <= now) return 'ended';
  if (event.start <= now) return 'live';
  if (differenceInMinutes(event.start, now) < STARTING_SOON_MINUTES) return 'starting_soon';
  return 'later';
}

export function dayLabel(day: Date, now: Date): string {
  const offset = differenceInCalendarDays(day, now);
  if (offset === 0) return 'Today';
  if (offset === 1) return 'Tomorrow';
  if (offset === -1) return 'Yesterday';
  if (offset > 1 && offset < 7) return format(day, 'EEEE');
  return format(day, 'EEE d MMM');
}

/** Drops ended meetings, sorts by start, and groups by calendar day. */
export function groupByDay(events: CalendarEvent[], now: Date): MeetingDayGroup[] {
  const groups = new Map<string, MeetingDayGroup>();
  const upcoming = events
    .filter((event) => meetingPhase(event, now) !== 'ended')
    .sort((a, b) => a.start.getTime() - b.start.getTime());

  for (const event of upcoming) {
    // A meeting already running since yesterday still belongs under Today.
    const day = event.start < now ? startOfDay(now) : startOfDay(event.start);
    const key = format(day, 'yyyy-MM-dd');
    const group = groups.get(key) ?? { key, label: dayLabel(day, now), meetings: [] };
    group.meetings.push(event);
    groups.set(key, group);
  }
  return [...groups.values()];
}

/** The meeting worth highlighting: live now, or the next timed one today. */
export function nextMeeting(events: CalendarEvent[], now: Date): CalendarEvent | null {
  const candidates = events
    .filter((event) => !event.isAllDay && meetingPhase(event, now) !== 'ended')
    .sort((a, b) => a.start.getTime() - b.start.getTime());
  const first = candidates[0];
  if (!first) return null;
  return first.start <= now || isSameDay(first.start, now) ? first : null;
}

export function detectProvider(url: string | null): ConferenceProvider | null {
  if (!url) return null;
  let host: string;
  try {
    host = new URL(url).hostname.toLowerCase();
  } catch {
    return null;
  }
  if (host === 'meet.google.com') return 'google_meet';
  if (host === 'zoom.us' || host.endsWith('.zoom.us')) return 'zoom';
  if (host === 'teams.microsoft.com' || host === 'teams.live.com') return 'teams';
  return 'other';
}

export const PROVIDER_LABELS: Record<ConferenceProvider, string> = {
  google_meet: 'Google Meet',
  zoom: 'Zoom',
  teams: 'Microsoft Teams',
  other: 'Video call',
};

export function relativeStartLabel(event: CalendarEvent, now: Date): string {
  const phase = meetingPhase(event, now);
  if (phase === 'ended') return 'Ended';
  if (phase === 'live') return 'Now';
  const minutes = differenceInMinutes(event.start, now);
  if (minutes < 1) return 'Starting now';
  if (minutes < 60) return `In ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (isSameDay(event.start, now)) return `In ${hours} h${minutes % 60 ? ` ${minutes % 60} min` : ''}`;
  return dayLabel(event.start, now);
}

export function timeRangeLabel(event: CalendarEvent): string {
  if (event.isAllDay) return 'All day';
  return `${format(event.start, 'HH:mm')} – ${format(event.end, 'HH:mm')}`;
}

export function personLabel(person: { name: string | null; email: string }): string {
  return person.name?.trim() || person.email;
}

export function initials(person: { name: string | null; email: string }): string {
  const source = personLabel(person);
  const parts = source.split(/[\s@._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || '?';
}

/** Groups past notes by how long ago they were made. */
export function recencyLabel(createdAt: Date, now: Date): 'Today' | 'Yesterday' | 'This week' | 'Earlier' {
  const offset = differenceInCalendarDays(now, createdAt);
  if (offset <= 0) return 'Today';
  if (offset === 1) return 'Yesterday';
  if (offset < 7) return 'This week';
  return 'Earlier';
}

/** Exposed for fixtures and tests that need a stable "tomorrow". */
export function atDayOffset(now: Date, days: number, hours: number, minutes = 0): Date {
  const day = addDays(startOfDay(now), days);
  day.setHours(hours, minutes, 0, 0);
  return day;
}

export interface TodayAgenda {
  /** The next timed meetings still to come or under way today, soonest first. */
  meetings: CalendarEvent[];
  /** How many more timed meetings remain today beyond `meetings`. */
  moreToday: number;
  /** The first timed meeting after today, shown when today is done. */
  nextLater: CalendarEvent | null;
}

/** What the menu-bar panel lists: all-day events are left out because they can't be joined. */
export function todayAgenda(events: CalendarEvent[], now: Date, limit = 3): TodayAgenda {
  const upcoming = events
    .filter((event) => !event.isAllDay && meetingPhase(event, now) !== 'ended')
    .sort((a, b) => a.start.getTime() - b.start.getTime());
  const today = upcoming.filter((event) => event.start <= now || isSameDay(event.start, now));
  return {
    meetings: today.slice(0, limit),
    moreToday: Math.max(0, today.length - limit),
    nextLater: upcoming.find((event) => !today.includes(event)) ?? null,
  };
}

/** "Layla, Omar +1": the other people coming, for one line of a meeting row. */
export function attendeeSummary(attendees: CalendarEvent['attendees'], shown = 2): string {
  const others = attendees.filter((attendee) => !attendee.isSelf && attendee.response !== 'declined');
  const names = others.slice(0, shown).map((attendee) => personLabel(attendee).split(' ')[0]);
  const rest = others.length - names.length;
  return rest > 0 ? `${names.join(', ')} +${rest}` : names.join(', ');
}

export function durationLabel(event: CalendarEvent): string {
  const minutes = differenceInMinutes(event.end, event.start);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
}
