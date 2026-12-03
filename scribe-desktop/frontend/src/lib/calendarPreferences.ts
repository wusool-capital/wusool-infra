import { z } from 'zod';

export const CALENDAR_PREFERENCES_KEY = 'wusoolscribe-calendar-preferences';
export const CALENDAR_PREFERENCES_EVENT = 'calendar-preferences-changed';

export const CalendarPreferencesSchema = z.object({
  startNotesOnJoin: z.boolean().default(true),
  showAllDayEvents: z.boolean().default(true),
});
export type CalendarPreferences = z.infer<typeof CalendarPreferencesSchema>;

export const DEFAULT_CALENDAR_PREFERENCES: CalendarPreferences = CalendarPreferencesSchema.parse({});

export function parseCalendarPreferences(raw: string | null): CalendarPreferences {
  if (!raw) return DEFAULT_CALENDAR_PREFERENCES;
  try {
    const parsed = CalendarPreferencesSchema.safeParse(JSON.parse(raw));
    return parsed.success ? parsed.data : DEFAULT_CALENDAR_PREFERENCES;
  } catch {
    return DEFAULT_CALENDAR_PREFERENCES;
  }
}

export function readCalendarPreferences(): CalendarPreferences {
  if (typeof window === 'undefined') return DEFAULT_CALENDAR_PREFERENCES;
  try {
    return parseCalendarPreferences(window.localStorage.getItem(CALENDAR_PREFERENCES_KEY));
  } catch {
    return DEFAULT_CALENDAR_PREFERENCES;
  }
}

export function writeCalendarPreferences(preferences: CalendarPreferences): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(CALENDAR_PREFERENCES_KEY, JSON.stringify(preferences));
    window.dispatchEvent(new CustomEvent(CALENDAR_PREFERENCES_EVENT));
  } catch {
    // A preference that fails to save falls back to the defaults; nothing else depends on it.
  }
}
