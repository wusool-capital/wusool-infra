import { addDays } from 'date-fns';
import type { CalendarEvent } from '@/types/calendar';

export const KINDS = [
  'with_others',
  'call_link',
  'just_you',
  'all_day',
  'focus_time',
  'out_of_office',
  'working_location',
  'declined',
] as const;
export type Kind = (typeof KINDS)[number];
export type KindChoices = Record<Kind, boolean>;

export const DEFAULT_KINDS: KindChoices = {
  with_others: true,
  call_link: true,
  just_you: false,
  all_day: true,
  focus_time: false,
  out_of_office: false,
  working_location: false,
  declined: false,
};

/** One kind per event; the first rule that matches wins, so a declined meeting is "declined". */
export function eventKind(event: CalendarEvent): Kind {
  if (event.selfResponse === 'declined') return 'declined';
  if (event.eventType !== 'default') return event.eventType;
  if (event.isAllDay) return 'all_day';
  if (event.attendees.some((attendee) => !attendee.isSelf)) return 'with_others';
  if (event.joinUrl) return 'call_link';
  return 'just_you';
}

export function visibleMeetings(events: CalendarEvent[], kinds: KindChoices): CalendarEvent[] {
  return events.filter((event) => kinds[eventKind(event)]);
}

/** Events not yet ended that start within the next 7 days, counted by kind. */
export function countByKind(events: CalendarEvent[], now: Date): Record<Kind, number> {
  const counts = Object.fromEntries(KINDS.map((kind) => [kind, 0])) as Record<Kind, number>;
  const horizon = addDays(now, 7);
  for (const event of events) {
    if (event.end <= now || event.start > horizon) continue;
    counts[eventKind(event)] += 1;
  }
  return counts;
}
