import { useCallback, useEffect, useState } from 'react';
import {
  CALENDAR_PREFERENCES_EVENT,
  DEFAULT_CALENDAR_PREFERENCES,
  readCalendarPreferences,
  writeCalendarPreferences,
  type CalendarPreferences,
} from '@/lib/calendarPreferences';

export function useCalendarPreferences(): {
  preferences: CalendarPreferences;
  updatePreferences: (patch: Partial<CalendarPreferences>) => void;
} {
  // Defaults first, then storage, so the static export renders the same markup on first paint.
  const [preferences, setPreferences] = useState<CalendarPreferences>(DEFAULT_CALENDAR_PREFERENCES);

  useEffect(() => {
    const sync = () => setPreferences(readCalendarPreferences());
    sync();
    window.addEventListener(CALENDAR_PREFERENCES_EVENT, sync);
    return () => window.removeEventListener(CALENDAR_PREFERENCES_EVENT, sync);
  }, []);

  const updatePreferences = useCallback((patch: Partial<CalendarPreferences>) => {
    writeCalendarPreferences({ ...readCalendarPreferences(), ...patch });
  }, []);

  return { preferences, updatePreferences };
}
