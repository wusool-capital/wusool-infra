import { z } from 'zod';
import { DEFAULT_KINDS, KINDS, type Kind } from '@/lib/calendarKinds';

export const CALENDAR_PREFERENCES_KEY = 'wusoolscribe-calendar-preferences';
export const CALENDAR_PREFERENCES_EVENT = 'calendar-preferences-changed';

const KindChoicesSchema = z.object(
  Object.fromEntries(KINDS.map((kind) => [kind, z.boolean().default(DEFAULT_KINDS[kind])])) as {
    [K in Kind]: z.ZodDefault<z.ZodBoolean>;
  }
);

// Before kinds existed, all-day events had their own switch; carry its value over.
function migrateAllDaySwitch(raw: unknown): unknown {
  if (!raw || typeof raw !== 'object') return raw;
  const { showAllDayEvents, kinds, ...rest } = raw as Record<string, unknown>;
  if (typeof showAllDayEvents !== 'boolean') return raw;
  const existing = kinds && typeof kinds === 'object' ? (kinds as Record<string, unknown>) : {};
  return { ...rest, kinds: { all_day: showAllDayEvents, ...existing } };
}

export const CalendarPreferencesSchema = z.preprocess(
  migrateAllDaySwitch,
  z.object({
    startNotesOnJoin: z.boolean().default(true),
    kinds: KindChoicesSchema.default({}),
  })
);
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
