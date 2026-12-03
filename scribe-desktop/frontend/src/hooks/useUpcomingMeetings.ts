import { useCallback, useEffect, useState } from 'react';
import { getUpcomingMeetings } from '@/services/calendarService';
import type { UpcomingMeetingsResult } from '@/types/calendar';

const REFRESH_MS = 60_000;
const CLOCK_TICK_MS = 30_000;

type UpcomingMeetingsState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | UpcomingMeetingsResult;

export function useUpcomingMeetings(): {
  state: UpcomingMeetingsState;
  now: Date;
  refresh: () => Promise<void>;
} {
  const [state, setState] = useState<UpcomingMeetingsState>({ status: 'loading' });
  const [now, setNow] = useState(() => new Date());

  const refresh = useCallback(async () => {
    try {
      setState(await getUpcomingMeetings());
    } catch (error) {
      console.error('Failed to load upcoming meetings:', error);
      setState({ status: 'error', message: 'Could not load your calendar.' });
    }
    setNow(new Date());
  }, []);

  useEffect(() => {
    void refresh();
    const refreshTimer = window.setInterval(() => void refresh(), REFRESH_MS);
    const clockTimer = window.setInterval(() => setNow(new Date()), CLOCK_TICK_MS);
    const onFocus = () => void refresh();
    window.addEventListener('focus', onFocus);
    return () => {
      window.clearInterval(refreshTimer);
      window.clearInterval(clockTimer);
      window.removeEventListener('focus', onFocus);
    };
  }, [refresh]);

  return { state, now, refresh };
}
