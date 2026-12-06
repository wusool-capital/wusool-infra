'use client';

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Image from 'next/image';
import { format } from 'date-fns';
import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { getVersion } from '@tauri-apps/api/app';
import { Circle, Loader2, Power, Settings } from 'lucide-react';
import { useUpcomingMeetings } from '@/hooks/useUpcomingMeetings';
import { useCalendarPreferences } from '@/hooks/useCalendarPreferences';
import { visibleMeetings } from '@/lib/calendarKinds';
import { todayAgenda } from '@/lib/calendar';
import { RecordingCard } from '@/components/tray-panel/RecordingCard';
import {
  AgendaSkeleton,
  CalendarError,
  CalendarNotConnected,
  MeetingAgenda,
} from '@/components/tray-panel/MeetingAgenda';
import { PANEL_SHOWN_EVENT, sendTrayAction, useTrayRecording } from '@/components/tray-panel/useTrayPanel';
import { useAuth } from '@/hooks/useAuth';

const THEME_KEY = 'wusoolscribe-theme';

/** The menu-bar panel: what's next today, and the recorder's controls. */
export default function TrayPanelPage() {
  const rootRef = useRef<HTMLDivElement>(null);
  const { state: calendar, now, refresh } = useUpcomingMeetings();
  const { preferences } = useCalendarPreferences();
  const { state, elapsedSeconds, meetingName } = useTrayRecording();
  const { state: auth } = useAuth();
  const signedOut = auth.status === 'signed_out';
  // undefined means "the default": the first meeting opens until the person picks another.
  const [expanded, setExpanded] = useState<string | null | undefined>(undefined);
  const [version, setVersion] = useState<string | null>(null);

  const agenda = useMemo(
    () =>
      todayAgenda(
        calendar.status === 'connected' ? visibleMeetings(calendar.meetings, preferences.kinds) : [],
        now
      ),
    [calendar, now, preferences.kinds]
  );
  const openId = expanded === undefined ? agenda.meetings[0]?.id ?? null : expanded;
  const recordingBusy = state.recording !== 'stopped';

  useEffect(() => {
    const unlisten = listen(PANEL_SHOWN_EVENT, () => {
      setExpanded(undefined);
      void refresh();
    });
    return () => {
      unlisten.then((fn) => fn());
    };
  }, [refresh]);

  useEffect(() => {
    getVersion().then(setVersion).catch(() => setVersion(null));
  }, []);

  // The main window owns the theme; follow it live.
  useEffect(() => {
    const apply = () => document.documentElement.classList.toggle('dark', localStorage.getItem(THEME_KEY) === 'dark');
    apply();
    window.addEventListener('storage', apply);
    return () => window.removeEventListener('storage', apply);
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') void sendTrayAction({ type: 'close' });
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // The native window follows the content's height, so the panel never scrolls or leaves a gap.
  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const report = () => void invoke('tray_panel_resize', { height: Math.ceil(root.getBoundingClientRect().height) }).catch(() => {});
    report();
    const observer = new ResizeObserver(report);
    observer.observe(root);
    return () => observer.disconnect();
  }, []);

  const toggle = (id: string) => setExpanded(openId === id ? null : id);

  return (
    <div
      ref={rootRef}
      className="flex max-h-[640px] w-full select-none flex-col overflow-hidden rounded-[12px] border border-border/80 bg-popover pb-1.5 text-popover-foreground [&>*]:shrink-0"
    >
      <header className="flex items-center justify-between px-3.5 pb-2 pt-3">
        <div className="flex items-center gap-2">
          <Image src="/logo-collapsed.png" alt="" width={18} height={18} className="rounded-[5px]" priority />
          <span className="text-[13px] font-semibold tracking-tight">
            Wusool<span className="font-normal text-muted-foreground">Scribe</span>
          </span>
        </div>
        <span className="text-[12px] tabular-nums text-muted-foreground">{format(now, 'EEE d MMM')}</span>
      </header>

      {/* Signed out, the main window shows the sign-in screen; the panel only points there. */}
      {signedOut && (
        <div className="px-1.5 pb-1">
          <MenuRow onClick={() => sendTrayAction({ type: 'open_window' })}>Sign in to WusoolScribe</MenuRow>
        </div>
      )}

      {!signedOut && state.recording !== 'stopped' && (
        <div className="pb-2">
          <RecordingCard recording={state.recording} elapsedSeconds={elapsedSeconds} meetingName={meetingName} />
        </div>
      )}

      {/* Only the agenda scrolls once the panel reaches MAX_HEIGHT in tray_panel.rs (640). */}
      {!signedOut && (
      <section aria-labelledby="today-heading" className="!shrink min-h-0 overflow-y-auto pb-1">
        <h2 id="today-heading" className="px-3.5 pb-1 pt-1 text-[12px] font-medium text-muted-foreground">
          Today
        </h2>
        {calendar.status === 'loading' && <AgendaSkeleton />}
        {calendar.status === 'sign_in_required' && <CalendarNotConnected reason="sign_in" />}
        {calendar.status === 'not_connected' && <CalendarNotConnected reason="not_connected" />}
        {calendar.status === 'error' && <CalendarError onRetry={() => void refresh()} />}
        {calendar.status === 'connected' && (
          <MeetingAgenda
            agenda={agenda}
            now={now}
            expandedId={openId}
            onToggle={toggle}
            startNotesOnJoin={preferences.startNotesOnJoin}
            recordingBusy={recordingBusy}
          />
        )}
      </section>
      )}

      {!signedOut && !recordingBusy && (
        <div className="mt-1 border-t border-border/70 px-1.5 pt-1.5">
          {state.can_record ? (
            <MenuRow onClick={() => sendTrayAction({ type: 'start_recording' })}>
              <Circle className="size-3.5 fill-destructive text-destructive" aria-hidden />
              Start recording
            </MenuRow>
          ) : (
            <MenuRow disabled>
              <Loader2 className="size-3.5 animate-spin motion-reduce:animate-none" aria-hidden />
              Downloading transcription model…
            </MenuRow>
          )}
        </div>
      )}

      <nav aria-label="Scribe" className="mt-1.5 flex items-center gap-0.5 border-t border-border/70 px-1.5 pt-1.5">
        {signedOut ? (
          <span className="mr-auto" />
        ) : (
          <MenuRow onClick={() => sendTrayAction({ type: 'open_window' })} className="mr-auto w-auto">
            Open WusoolScribe
          </MenuRow>
        )}
        {!signedOut && version && (
          <button
            type="button"
            title="Check for updates"
            onClick={() => sendTrayAction({ type: 'check_updates' })}
            className="h-7 rounded-[7px] px-2 text-[11.5px] tabular-nums text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:bg-accent focus-visible:outline-none"
          >
            v{version}
          </button>
        )}
        {!signedOut && (
          <IconButton label="Settings" onClick={() => sendTrayAction({ type: 'open_settings' })}>
            <Settings aria-hidden />
          </IconButton>
        )}
        <IconButton label="Quit WusoolScribe" onClick={() => sendTrayAction({ type: 'quit' })}>
          <Power aria-hidden />
        </IconButton>
      </nav>
    </div>
  );
}

function IconButton({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className="flex size-7 items-center justify-center rounded-[7px] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:bg-accent focus-visible:outline-none [&_svg]:size-3.5"
    >
      {children}
    </button>
  );
}

function MenuRow({
  children,
  onClick,
  disabled,
  className = 'w-full',
}: {
  children: React.ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`flex h-7 items-center gap-2 rounded-[7px] px-2 text-left text-[13px] transition-colors duration-100 hover:bg-accent focus-visible:bg-accent focus-visible:outline-none disabled:pointer-events-none disabled:text-muted-foreground ${className}`}
    >
      {children}
    </button>
  );
}
