import { useCallback, useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { emit } from '@tauri-apps/api/event';
import {
  CalendarConnectionSchema,
  CONNECTION_CHANGED_EVENT,
  toConnectError,
  type CalendarConnection,
  type CalendarConnectError,
} from '@/lib/calendarConnection';

const POLL_MS = 3_000;
const POLL_LIMIT_MS = 5 * 60_000;

type ConnectionState =
  | { status: 'loading' }
  | { status: 'ready'; connection: CalendarConnection }
  | { status: 'error'; error: CalendarConnectError };

export function useCalendarConnection(): {
  state: ConnectionState;
  waiting: boolean;
  error: CalendarConnectError | null;
  connect: () => Promise<void>;
  disconnect: () => Promise<void>;
  refresh: () => Promise<CalendarConnection | null>;
} {
  const [state, setState] = useState<ConnectionState>({ status: 'loading' });
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<CalendarConnectError | null>(null);
  const pollTimer = useRef<number | null>(null);

  const refresh = useCallback(async (): Promise<CalendarConnection | null> => {
    try {
      const connection = CalendarConnectionSchema.parse(await invoke('calendar_connection_status'));
      setState({ status: 'ready', connection });
      return connection;
    } catch (raw) {
      setState({ status: 'error', error: toConnectError(raw) });
      return null;
    }
  }, []);

  const stopPolling = useCallback(() => {
    if (pollTimer.current !== null) window.clearInterval(pollTimer.current);
    pollTimer.current = null;
    setWaiting(false);
  }, []);

  useEffect(() => {
    void refresh();
    const onFocus = () => void refresh();
    window.addEventListener('focus', onFocus);
    return () => {
      window.removeEventListener('focus', onFocus);
      stopPolling();
    };
  }, [refresh, stopPolling]);

  const connect = useCallback(async () => {
    setError(null);
    try {
      await invoke('calendar_connect');
    } catch (raw) {
      setError(toConnectError(raw));
      return;
    }
    // The browser finishes the grant; watch for it so Scribe updates without a click.
    stopPolling();
    setWaiting(true);
    const startedAt = Date.now();
    pollTimer.current = window.setInterval(async () => {
      const connection = await refresh();
      if (connection?.connected) {
        stopPolling();
        await emit(CONNECTION_CHANGED_EVENT);
      } else if (Date.now() - startedAt > POLL_LIMIT_MS) {
        stopPolling();
      }
    }, POLL_MS);
  }, [refresh, stopPolling]);

  const disconnect = useCallback(async () => {
    setError(null);
    try {
      await invoke('calendar_disconnect');
      await refresh();
    } catch (raw) {
      setError(toConnectError(raw));
    }
  }, [refresh]);

  return { state, waiting, error, connect, disconnect, refresh };
}
