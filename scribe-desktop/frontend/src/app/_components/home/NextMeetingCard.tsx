import { NotebookPen, Video } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { meetingPhase, relativeStartLabel, timeRangeLabel } from '@/lib/calendar';
import { cn } from '@/lib/utils';
import type { CalendarEvent } from '@/types/calendar';
import { AttendeeStack, MeetingPlace } from './MeetingParts';

interface NextMeetingCardProps {
  event: CalendarEvent;
  now: Date;
  onOpen: (event: CalendarEvent) => void;
  onJoin: (event: CalendarEvent) => void;
  onStartNotes: (event: CalendarEvent) => void;
}

export function NextMeetingCard({ event, now, onOpen, onJoin, onStartNotes }: NextMeetingCardProps) {
  const phase = meetingPhase(event, now);
  const isLive = phase === 'live';

  return (
    <article
      aria-label="Next meeting"
      className={cn(
        'rounded-xl border bg-card p-5 shadow-sm transition-colors',
        isLive ? 'border-success/40' : phase === 'starting_soon' ? 'border-primary/40' : 'border-border'
      )}
    >
      <div className="flex items-center gap-2 text-xs font-medium">
        {isLive && (
          <span className="relative flex size-2" aria-hidden>
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-success opacity-60 motion-reduce:animate-none" />
            <span className="relative inline-flex size-2 rounded-full bg-success" />
          </span>
        )}
        <span className={isLive ? 'text-success' : 'text-primary'}>{relativeStartLabel(event, now)}</span>
        <span className="text-muted-foreground">· {timeRangeLabel(event)}</span>
      </div>

      <button
        type="button"
        onClick={() => onOpen(event)}
        className="mt-2 block max-w-full rounded text-left text-lg font-semibold leading-snug text-foreground outline-none hover:underline hover:underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring"
      >
        {event.title || 'Untitled meeting'}
      </button>

      <div className="mt-2 flex items-center gap-3 text-sm text-muted-foreground">
        <MeetingPlace event={event} />
        <AttendeeStack attendees={event.attendees} />
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        {event.joinUrl && (
          <Button onClick={() => onJoin(event)} variant={isLive ? 'green' : 'default'}>
            <Video aria-hidden />
            Join meeting
          </Button>
        )}
        <Button variant="outline" onClick={() => onStartNotes(event)}>
          <NotebookPen aria-hidden />
          Start notes
        </Button>
      </div>
    </article>
  );
}
