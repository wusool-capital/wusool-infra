'use client';

import { useMemo, useState } from 'react';
import Link from 'next/link';
import { format } from 'date-fns';
import { motion, useReducedMotion } from 'framer-motion';
import { Mic, Speaker } from 'lucide-react';
import { ScrollArea } from '@/components/ui/scroll-area';
import { PermissionWarning } from '@/components/PermissionWarning';
import { useConfig } from '@/contexts/ConfigContext';
import { usePermissionCheck } from '@/hooks/usePermissionCheck';
import { useIsLinux } from '@/hooks/usePlatform';
import { useUpcomingMeetings } from '@/hooks/useUpcomingMeetings';
import { useJoinMeeting } from '@/hooks/useJoinMeeting';
import { useCalendarPreferences } from '@/hooks/useCalendarPreferences';
import { nextMeeting } from '@/lib/calendar';
import type { CalendarEvent } from '@/types/calendar';
import { NextMeetingCard } from './NextMeetingCard';
import { UpcomingMeetings } from './UpcomingMeetings';
import { RecentNotes } from './RecentNotes';
import { MeetingDetailSheet } from './MeetingDetailSheet';

function greeting(now: Date): string {
  const hour = now.getHours();
  if (hour < 12) return 'Good morning';
  if (hour < 18) return 'Good afternoon';
  return 'Good evening';
}

/** The idle home screen: what's coming up, and the notes already taken. */
export function HomeDashboard() {
  const { state, now, refresh } = useUpcomingMeetings();
  const { joinMeeting, startNotes } = useJoinMeeting();
  const { preferences } = useCalendarPreferences();
  const { selectedDevices } = useConfig();
  const { checkPermissions, isChecking, hasSystemAudio, hasMicrophone } = usePermissionCheck();
  const isLinux = useIsLinux();
  const reduceMotion = useReducedMotion();
  const [selected, setSelected] = useState<CalendarEvent | null>(null);

  const meetings = useMemo(
    () =>
      state.status === 'connected'
        ? state.meetings.filter((event) => preferences.showAllDayEvents || !event.isAllDay)
        : [],
    [state, preferences.showAllDayEvents]
  );
  const highlighted = nextMeeting(meetings, now);
  const listed = highlighted ? meetings.filter((event) => event.id !== highlighted.id) : meetings;

  const handleStartNotes = (event: CalendarEvent) => {
    setSelected(null);
    startNotes(event);
  };
  const handleJoin = (event: CalendarEvent) => {
    setSelected(null);
    void joinMeeting(event);
  };

  return (
    <ScrollArea className="h-full w-full bg-background">
      <motion.div
        initial={reduceMotion ? false : { opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.25, ease: 'easeOut' }}
        className="mx-auto w-full max-w-6xl px-8 pb-40 pt-12 lg:px-12"
      >
        <header>
          <p className="text-sm text-muted-foreground">{format(now, 'EEEE, d MMMM')}</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-foreground">{greeting(now)}</h1>
        </header>

        {!isChecking && !isLinux && (
          <div className="mt-6">
            <PermissionWarning
              hasMicrophone={hasMicrophone}
              hasSystemAudio={hasSystemAudio}
              onRecheck={checkPermissions}
              isRechecking={isChecking}
            />
          </div>
        )}

        {/* Wide windows put notes beside the agenda instead of leaving empty margins. */}
        <div className="mt-10 grid gap-12 lg:grid-cols-[minmax(0,1fr)_minmax(280px,360px)] lg:gap-14">
          <section aria-labelledby="coming-up-heading" className="min-w-0">
            <div className="mb-3 flex items-baseline justify-between">
              <h2 id="coming-up-heading" className="text-sm font-semibold text-foreground">
                Coming up
              </h2>
              {state.status === 'connected' && (
                <Link
                  href="/settings?tab=calendar"
                  className="rounded text-xs text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  Calendar settings
                </Link>
              )}
            </div>
            {highlighted && (
              <div className="mb-5">
                <NextMeetingCard
                  event={highlighted}
                  now={now}
                  onOpen={setSelected}
                  onJoin={handleJoin}
                  onStartNotes={handleStartNotes}
                />
              </div>
            )}
            {(!highlighted || listed.length > 0 || state.status !== 'connected') && (
              <UpcomingMeetings
                state={state}
                meetings={listed}
                now={now}
                onRetry={() => void refresh()}
                onOpen={setSelected}
                onJoin={handleJoin}
              />
            )}
          </section>

          <section aria-labelledby="notes-heading" className="min-w-0">
            <h2 id="notes-heading" className="mb-3 text-sm font-semibold text-foreground">
              Recent notes
            </h2>
            <RecentNotes now={now} />
          </section>
        </div>

        <footer className="mt-12 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-border pt-4 text-xs text-muted-foreground">
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <Mic className="size-3.5 shrink-0" aria-hidden />
            <span className="truncate">{selectedDevices.micDevice ?? 'System default'}</span>
          </span>
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <Speaker className="size-3.5 shrink-0" aria-hidden />
            <span className="truncate">{selectedDevices.systemDevice ?? 'System default'}</span>
          </span>
          <Link href="/settings?tab=recording" className="underline underline-offset-4 hover:text-foreground">
            Change
          </Link>
        </footer>
      </motion.div>

      <MeetingDetailSheet
        event={selected}
        now={now}
        onClose={() => setSelected(null)}
        onJoin={handleJoin}
        onStartNotes={handleStartNotes}
      />
    </ScrollArea>
  );
}
