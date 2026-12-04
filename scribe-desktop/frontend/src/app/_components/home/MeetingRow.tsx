import { Video } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { meetingPhase, timeRangeLabel } from '@/lib/calendar';
import { cn } from '@/lib/utils';
import type { CalendarEvent } from '@/types/calendar';
import { AttendeeStack, MeetingPlace } from './MeetingParts';

interface MeetingRowProps {
  event: CalendarEvent;
  now: Date;
  onOpen: (event: CalendarEvent) => void;
  onJoin: (event: CalendarEvent) => void;
}

export function MeetingRow({ event, now, onOpen, onJoin }: MeetingRowProps) {
  const phase = meetingPhase(event, now);
  const isImminent = phase === 'live' || phase === 'starting_soon';

  return (
    <li className="group relative flex items-center gap-4 rounded-lg px-3 py-2.5 transition-colors duration-150 hover:bg-accent/60 focus-within:bg-accent/60">
      <span
        aria-hidden
        className={cn(
          'h-9 w-1 shrink-0 rounded-full',
          phase === 'live' ? 'bg-success' : isImminent ? 'bg-primary' : 'bg-border'
        )}
      />
      {/* The whole row opens the detail; the stretched ::after keeps Join as its own target. */}
      <button
        type="button"
        onClick={() => onOpen(event)}
        className="min-w-0 flex-1 text-left outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:ring-2 focus-visible:after:ring-ring"
      >
        <span className="block truncate text-sm font-medium text-foreground">{event.title || 'Untitled meeting'}</span>
        <span className="mt-0.5 flex min-w-0 items-center gap-3 text-xs text-muted-foreground">
          <span className="shrink-0 tabular-nums">{timeRangeLabel(event)}</span>
          <MeetingPlace event={event} />
        </span>
      </button>
      <AttendeeStack attendees={event.attendees} className="relative hidden shrink-0 sm:flex" />
      {event.joinUrl && (
        <Button
          size="sm"
          variant={isImminent ? 'default' : 'outline'}
          onClick={() => onJoin(event)}
          aria-label={`Join ${event.title}`}
          className={cn(
            'relative shrink-0 transition-opacity duration-150',
            !isImminent && 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100'
          )}
        >
          <Video aria-hidden />
          Join
        </Button>
      )}
    </li>
  );
}
