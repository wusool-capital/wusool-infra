import { useCallback, useEffect, useRef, useState } from 'react';
import { listen } from '@tauri-apps/api/event';
import { getUpcomingMeetings } from '@/services/calendarService';
import { forgetUpcomingMeetings, rememberUpcomingMeetings } from '@/lib/calendarMeetingTitle';
import { AUTH_CHANGED_EVENT } from '@/hooks/useAuth';
import { CONNECTION_CHANGED_EVENT } from '@/lib/calendarConnection';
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

  // Timer, focus and retry can overlap; only the newest request may update the list.
  const latestRequest = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++latestRequest.current;
    let next: UpcomingMeetingsState;
    try {
      next = await getUpcomingMeetings();
    } catch (error) {
      console.error('Failed to load upcoming meetings:', error);
      next = { status: 'error', message: 'Could not load your calendar.' };
    }
    if (request !== latestRequest.current) return;
    if (next.status === 'connected') rememberUpcomingMeetings(next.meetings);
    else if (next.status !== 'error') forgetUpcomingMeetings();
    setState(next);
    setNow(new Date());
  }, []);

  useEffect(() => {
    void refresh();
    const refreshTimer = window.setInterval(() => void refresh(), REFRESH_MS);
    const clockTimer = window.setInterval(() => setNow(new Date()), CLOCK_TICK_MS);
    const onFocus = () => void refresh();
    window.addEventListener('focus', onFocus);
    // Signing in or out changes whose meetings these are.
    const unlistenAuth = listen(AUTH_CHANGED_EVENT, () => void refresh());
    const unlistenConnection = listen(CONNECTION_CHANGED_EVENT, () => void refresh());
    return () => {
      unlistenAuth.then((fn) => fn());
      unlistenConnection.then((fn) => fn());
      window.clearInterval(refreshTimer);
      window.clearInterval(clockTimer);
      window.removeEventListener('focus', onFocus);
    };
  }, [refresh]);

  return { state, now, refresh };
}
