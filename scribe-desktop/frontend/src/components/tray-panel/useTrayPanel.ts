import { useCallback, useEffect, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { z } from 'zod';

export const TrayRecordingSchema = z.enum([
  'stopped',
  'starting',
  'recording',
  'pausing',
  'paused',
  'resuming',
  'stopping',
]);
export type TrayRecording = z.infer<typeof TrayRecordingSchema>;

const TrayPanelStateSchema = z.object({
  recording: TrayRecordingSchema,
  can_record: z.boolean(),
});
type TrayPanelState = z.infer<typeof TrayPanelStateSchema>;

const RecordingTimesSchema = z.object({
  active_duration: z.number().nullable(),
  is_paused: z.boolean(),
});

/** Mirrors `TrayPanelAction` in src-tauri/src/tray_panel.rs. */
export type TrayPanelAction =
  | { type: 'start_recording' }
  | { type: 'pause_recording' }
  | { type: 'resume_recording' }
  | { type: 'stop_recording' }
  | { type: 'open_notepad' }
  | { type: 'open_window' }
  | { type: 'open_settings' }
  | { type: 'open_calendar_settings' }
  | { type: 'connect_calendar' }
  | { type: 'check_updates' }
  | { type: 'view_changelog' }
  | { type: 'quit' }
  | { type: 'start_notes'; title: string }
  | { type: 'join_meeting'; url: string; title: string; start_notes: boolean }
  | { type: 'close' };

export function sendTrayAction(action: TrayPanelAction): Promise<void> {
  return invoke<void>('tray_panel_action', { action }).catch((error: unknown) => {
    console.error('[TrayPanel] action failed:', action.type, error);
  });
}

export const PANEL_SHOWN_EVENT = 'tray-panel-shown';

/** Recording state for the panel, plus a timer that ticks between backend reads. */
export function useTrayRecording(): {
  state: TrayPanelState;
  elapsedSeconds: number | null;
  meetingName: string | null;
} {
  const [state, setState] = useState<TrayPanelState>({ recording: 'stopped', can_record: true });
  const [base, setBase] = useState<{ seconds: number; readAt: number; paused: boolean } | null>(null);
  const [meetingName, setMeetingName] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());

  const readTimes = useCallback(async () => {
    try {
      const times = RecordingTimesSchema.parse(await invoke('get_recording_state'));
      setBase(
        times.active_duration === null
          ? null
          : { seconds: times.active_duration, readAt: Date.now(), paused: times.is_paused }
      );
      setMeetingName(await invoke<string | null>('get_recording_meeting_name'));
    } catch (error) {
      console.error('[TrayPanel] failed to read recording times:', error);
    }
  }, []);

  const readState = useCallback(async () => {
    try {
      setState(TrayPanelStateSchema.parse(await invoke('tray_panel_state')));
    } catch (error) {
      console.error('[TrayPanel] failed to read state:', error);
    }
  }, []);

  useEffect(() => {
    void readState();
    const unlistenState = listen('tray-state-changed', ({ payload }) => {
      const parsed = TrayPanelStateSchema.safeParse(payload);
      if (parsed.success) setState(parsed.data);
    });
    const unlistenShown = listen(PANEL_SHOWN_EVENT, () => void readState());
    return () => {
      unlistenState.then((fn) => fn());
      unlistenShown.then((fn) => fn());
    };
  }, [readState]);

  const isLive = state.recording !== 'stopped';
  useEffect(() => {
    if (!isLive) {
      setBase(null);
      setMeetingName(null);
      return;
    }
    void readTimes();
    const tick = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(tick);
  }, [isLive, state.recording, readTimes]);

  const elapsedSeconds = base
    ? Math.floor(base.seconds + (base.paused ? 0 : (now - base.readAt) / 1000))
    : null;

  return { state, elapsedSeconds, meetingName };
}
