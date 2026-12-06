import { motion, useReducedMotion } from 'framer-motion';
import { CalendarDays, MapPin, NotebookPen, RefreshCw, Users, Video } from 'lucide-react';
import {
  PROVIDER_LABELS,
  attendeeSummary,
  dayLabel,
  durationLabel,
  meetingPhase,
  relativeStartLabel,
  timeRangeLabel,
  type TodayAgenda,
} from '@/lib/calendar';
import { cn } from '@/lib/utils';
import type { CalendarEvent } from '@/types/calendar';
import { format } from 'date-fns';
import { PanelButton } from './PanelButton';
import { sendTrayAction, type TrayPanelAction } from './useTrayPanel';

interface MeetingAgendaProps {
  agenda: TodayAgenda;
  now: Date;
  expandedId: string | null;
  onToggle: (id: string) => void;
  startNotesOnJoin: boolean;
  /** Recording already: joining only opens the call. */
  recordingBusy: boolean;
}

export function MeetingAgenda({ agenda, now, expandedId, onToggle, startNotesOnJoin, recordingBusy }: MeetingAgendaProps) {
  const join = (event: CalendarEvent) => {
    if (!event.joinUrl) return;
    void sendTrayAction({
      type: 'join_meeting',
      url: event.joinUrl,
      title: event.title,
      start_notes: startNotesOnJoin && !recordingBusy,
    });
  };

  if (agenda.meetings.length === 0) {
    return (
      <div className="px-3.5 py-2">
        <p className="text-[13px] font-medium">No more meetings today</p>
        {agenda.nextLater && (
          <p className="mt-0.5 truncate text-[12px] text-muted-foreground">
            Next: {agenda.nextLater.title} · {dayLabel(agenda.nextLater.start, now)}{' '}
            {format(agenda.nextLater.start, 'HH:mm')}
          </p>
        )}
      </div>
    );
  }

  return (
    <ul className="space-y-0.5 px-1.5">
      {agenda.meetings.map((event) =>
        event.id === expandedId ? (
          <ExpandedMeeting
            key={event.id}
            event={event}
            now={now}
            onCollapse={() => onToggle(event.id)}
            onJoin={join}
            joinLabel={startNotesOnJoin && !recordingBusy ? 'Join & record' : 'Join'}
            recordingBusy={recordingBusy}
          />
        ) : (
          <MeetingRow key={event.id} event={event} now={now} onExpand={() => onToggle(event.id)} onJoin={join} />
        )
      )}
      {agenda.moreToday > 0 && (
        <li>
          <button
            type="button"
            onClick={() => sendTrayAction({ type: 'open_window' })}
            className="w-full rounded-[7px] px-2 py-1.5 text-left text-[12px] text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {agenda.moreToday} more today
          </button>
        </li>
      )}
    </ul>
  );
}

function StartLabel({ event, now, className }: { event: CalendarEvent; now: Date; className?: string }) {
  const phase = meetingPhase(event, now);
  if (phase === 'live') {
    return (
      <span className={cn('inline-flex items-center gap-1 font-medium text-success', className)}>
        <span className="size-1.5 rounded-full bg-success" aria-hidden />
        Now
      </span>
    );
  }
  return (
    <span className={cn(phase === 'starting_soon' ? 'font-medium text-primary' : 'text-muted-foreground', className)}>
      {relativeStartLabel(event, now)}
    </span>
  );
}

function MeetingRow({
  event,
  now,
  onExpand,
  onJoin,
}: {
  event: CalendarEvent;
  now: Date;
  onExpand: () => void;
  onJoin: (event: CalendarEvent) => void;
}) {
  const phase = meetingPhase(event, now);
  return (
    <li className="group relative flex items-center gap-2.5 rounded-[8px] px-2 py-1.5 transition-colors duration-150 hover:bg-accent/70">
      {/* The stretched ::after makes the whole row expand it, while Join stays its own target. */}
      <button
        type="button"
        onClick={onExpand}
        aria-expanded={false}
        className="flex min-w-0 flex-1 items-center gap-2.5 text-left outline-none after:absolute after:inset-0 after:rounded-[8px] focus-visible:after:ring-2 focus-visible:after:ring-ring"
      >
        <span className="w-10 shrink-0 text-[12.5px] font-medium tabular-nums">{format(event.start, 'HH:mm')}</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium">{event.title || 'Untitled meeting'}</span>
          <span className="flex items-center gap-1 truncate text-[11.5px] text-muted-foreground">
            {event.provider ? PROVIDER_LABELS[event.provider] : event.location ?? durationLabel(event)}
            <span aria-hidden>·</span>
            <StartLabel event={event} now={now} />
          </span>
        </span>
      </button>
      {event.joinUrl && (
        <PanelButton
          variant={phase === 'live' ? 'live' : phase === 'starting_soon' ? 'primary' : 'secondary'}
          size="sm"
          className="relative"
          aria-label={`Join ${event.title}`}
          onClick={() => onJoin(event)}
        >
          Join
        </PanelButton>
      )}
    </li>
  );
}

function ExpandedMeeting({
  event,
  now,
  onCollapse,
  onJoin,
  joinLabel,
  recordingBusy,
}: {
  event: CalendarEvent;
  now: Date;
  onCollapse: () => void;
  onJoin: (event: CalendarEvent) => void;
  joinLabel: string;
  recordingBusy: boolean;
}) {
  const reduceMotion = useReducedMotion();
  const phase = meetingPhase(event, now);
  const people = attendeeSummary(event.attendees);

  return (
    <motion.li
      layout={!reduceMotion}
      initial={reduceMotion ? false : { opacity: 0.6 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.18, ease: 'easeOut' }}
      className={cn(
        'rounded-[10px] bg-muted/70 p-3',
        phase === 'live' && 'shadow-[inset_0_0_0_1px_hsl(var(--success)/0.35)]'
      )}
    >
      <button
        type="button"
        onClick={onCollapse}
        aria-expanded
        className="block w-full rounded-[4px] text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span className="flex items-center gap-1.5 text-[12px]">
          <StartLabel event={event} now={now} />
          <span className="text-muted-foreground">· {timeRangeLabel(event)}</span>
        </span>
        <span className="mt-1 line-clamp-2 block text-[14px] font-semibold leading-snug tracking-tight">
          {event.title || 'Untitled meeting'}
        </span>
      </button>

      <motion.dl
          initial={reduceMotion ? false : { opacity: 0, y: -2 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.16, delay: 0.04 }}
          className="mt-2 space-y-1 text-[12px] text-muted-foreground"
        >
          {(event.provider || event.joinUrl) && (
            <Detail icon={<Video aria-hidden />} label="Call">
              {event.provider ? PROVIDER_LABELS[event.provider] : 'Video call'} · {durationLabel(event)}
            </Detail>
          )}
          {event.location && (
            <Detail icon={<MapPin aria-hidden />} label="Location">
              {event.location}
            </Detail>
          )}
          {people && (
            <Detail icon={<Users aria-hidden />} label="People">
              {people}
            </Detail>
          )}
          {event.description && (
            <div className="pl-5">
              <dt className="sr-only">Description</dt>
              <dd className="line-clamp-2 whitespace-pre-line text-[11.5px] leading-snug">{event.description}</dd>
            </div>
          )}
      </motion.dl>

      <div className="mt-3 flex gap-1.5">
        {event.joinUrl && (
          <PanelButton variant={phase === 'live' ? 'live' : 'primary'} onClick={() => onJoin(event)} className="flex-1">
            <Video aria-hidden />
            {joinLabel}
          </PanelButton>
        )}
        <PanelButton
          variant="secondary"
          disabled={recordingBusy}
          onClick={() => sendTrayAction({ type: 'start_notes', title: event.title })}
          className={event.joinUrl ? undefined : 'flex-1'}
        >
          <NotebookPen aria-hidden />
          {event.joinUrl ? 'Notes only' : 'Start notes'}
        </PanelButton>
      </div>
    </motion.li>
  );
}

function Detail({ icon, label, children }: { icon: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 items-start gap-2 [&_svg]:mt-[3px] [&_svg]:size-3 [&_svg]:shrink-0">
      {icon}
      <dt className="sr-only">{label}</dt>
      <dd className="line-clamp-2 min-w-0 leading-snug">{children}</dd>
    </div>
  );
}

const CALENDAR_PROMPTS = {
  sign_in: {
    title: 'Sign in to see your meetings',
    action: 'Sign in with Google',
    send: { type: 'connect_calendar' },
  },
  not_connected: {
    title: "Your calendar isn't connected",
    action: 'Calendar settings',
    send: { type: 'open_settings' },
  },
} as const satisfies Record<string, { title: string; action: string; send: TrayPanelAction }>;

export function CalendarNotConnected({ reason }: { reason: keyof typeof CALENDAR_PROMPTS }) {
  const prompt = CALENDAR_PROMPTS[reason];
  return (
    <button
      type="button"
      onClick={() => sendTrayAction(prompt.send)}
      className="mx-1.5 flex w-[calc(100%-12px)] items-center gap-2.5 rounded-[8px] px-2 py-2 text-left transition-colors hover:bg-accent/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <span className="flex size-7 shrink-0 items-center justify-center rounded-[7px] bg-muted text-muted-foreground">
        <CalendarDays className="size-3.5" aria-hidden />
      </span>
      <span className="min-w-0">
        <span className="block text-[13px] font-medium">{prompt.title}</span>
        <span className="block text-[12px] text-primary">{prompt.action}</span>
      </span>
    </button>
  );
}

export function CalendarError({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="flex items-center justify-between gap-2 px-3.5 py-2">
      <p className="text-[12.5px] text-muted-foreground">Couldn&apos;t load your calendar</p>
      <PanelButton variant="ghost" size="sm" onClick={onRetry}>
        <RefreshCw aria-hidden />
        Retry
      </PanelButton>
    </div>
  );
}

export function AgendaSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading meetings" className="space-y-2 px-3.5 py-1.5">
      {[0, 1].map((i) => (
        <div key={i} className="flex items-center gap-3">
          <div className="h-3 w-9 animate-pulse rounded bg-muted motion-reduce:animate-none" />
          <div className="h-3 flex-1 animate-pulse rounded bg-muted motion-reduce:animate-none" />
        </div>
      ))}
    </div>
  );
}
