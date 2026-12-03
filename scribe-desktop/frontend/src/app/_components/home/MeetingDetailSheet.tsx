import { format } from 'date-fns';
import { Check, Clock, Copy, HelpCircle, MapPin, NotebookPen, User, Video, X } from 'lucide-react';
import { toast } from 'sonner';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Button } from '@/components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { PROVIDER_LABELS, initials, meetingPhase, personLabel, relativeStartLabel, timeRangeLabel } from '@/lib/calendar';
import type { AttendeeResponse, CalendarEvent } from '@/types/calendar';

interface MeetingDetailSheetProps {
  event: CalendarEvent | null;
  now: Date;
  onClose: () => void;
  onJoin: (event: CalendarEvent) => void;
  onStartNotes: (event: CalendarEvent) => void;
}

const RESPONSE_META: Record<AttendeeResponse, { label: string; icon: typeof Check; className: string }> = {
  accepted: { label: 'Going', icon: Check, className: 'text-success' },
  tentative: { label: 'Maybe', icon: HelpCircle, className: 'text-warning' },
  declined: { label: 'Not going', icon: X, className: 'text-destructive' },
  needs_action: { label: 'No reply', icon: Clock, className: 'text-muted-foreground' },
};

export function MeetingDetailSheet({ event, now, onClose, onJoin, onStartNotes }: MeetingDetailSheetProps) {
  return (
    <Sheet open={event !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 overflow-y-auto p-0 sm:max-w-md">
        {event && <MeetingDetail event={event} now={now} onJoin={onJoin} onStartNotes={onStartNotes} />}
      </SheetContent>
    </Sheet>
  );
}

function MeetingDetail({ event, now, onJoin, onStartNotes }: Omit<MeetingDetailSheetProps, 'event' | 'onClose'> & { event: CalendarEvent }) {
  const isLive = meetingPhase(event, now) === 'live';
  const copyLink = async () => {
    if (!event.joinUrl) return;
    try {
      await navigator.clipboard.writeText(event.joinUrl);
      toast.success('Meeting link copied');
    } catch {
      toast.error('Could not copy the link');
    }
  };

  return (
    <>
      <SheetHeader className="space-y-1 border-b border-border p-6 pr-12 text-left">
        <p className={isLive ? 'text-xs font-medium text-success' : 'text-xs font-medium text-primary'}>
          {relativeStartLabel(event, now)}
        </p>
        <SheetTitle className="text-xl leading-snug">{event.title || 'Untitled meeting'}</SheetTitle>
        <SheetDescription>
          {format(event.start, 'EEEE d MMMM')} · {timeRangeLabel(event)}
        </SheetDescription>
      </SheetHeader>

      <div className="flex flex-wrap gap-2 border-b border-border px-6 py-4">
        {event.joinUrl && (
          <Button onClick={() => onJoin(event)} variant={isLive ? 'green' : 'default'}>
            <Video aria-hidden />
            Join{event.provider ? ` ${PROVIDER_LABELS[event.provider]}` : ''}
          </Button>
        )}
        <Button variant="outline" onClick={() => onStartNotes(event)}>
          <NotebookPen aria-hidden />
          Start notes
        </Button>
      </div>

      <dl className="space-y-4 px-6 py-5 text-sm">
        {event.joinUrl && (
          <DetailRow icon={<Video className="size-4" aria-hidden />} label="Video call">
            <div className="flex min-w-0 items-center gap-1">
              <span className="min-w-0 truncate text-muted-foreground">{event.joinUrl}</span>
              <Button size="icon" variant="ghost" className="size-7 shrink-0" onClick={copyLink} aria-label="Copy meeting link">
                <Copy aria-hidden />
              </Button>
            </div>
          </DetailRow>
        )}
        {event.location && (
          <DetailRow icon={<MapPin className="size-4" aria-hidden />} label="Location">
            {event.location}
          </DetailRow>
        )}
        {event.organizer && (
          <DetailRow icon={<User className="size-4" aria-hidden />} label="Organizer">
            {personLabel(event.organizer)}
          </DetailRow>
        )}
      </dl>

      {event.attendees.length > 0 && (
        <section className="border-t border-border px-6 py-5" aria-labelledby="attendees-heading">
          <h3 id="attendees-heading" className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            {event.attendees.length} {event.attendees.length === 1 ? 'person' : 'people'}
          </h3>
          <ul className="mt-3 space-y-2.5">
            {event.attendees.map((attendee) => {
              const meta = RESPONSE_META[attendee.response];
              const Icon = meta.icon;
              return (
                <li key={attendee.email} className="flex items-center gap-3">
                  <Avatar className="size-7">
                    <AvatarFallback className="bg-muted text-[11px] font-medium text-muted-foreground">
                      {initials(attendee)}
                    </AvatarFallback>
                  </Avatar>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm text-foreground">
                      {personLabel(attendee)}
                      {attendee.isSelf && <span className="text-muted-foreground"> (you)</span>}
                    </p>
                    {attendee.name && <p className="truncate text-xs text-muted-foreground">{attendee.email}</p>}
                  </div>
                  <span className={`inline-flex shrink-0 items-center gap-1 text-xs ${meta.className}`}>
                    <Icon className="size-3.5" aria-hidden />
                    {meta.label}
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {event.description && (
        <section className="border-t border-border px-6 py-5" aria-labelledby="description-heading">
          <h3 id="description-heading" className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Description
          </h3>
          {/* Plain text on purpose: calendar descriptions come from outside the organisation. */}
          <p className="mt-2 whitespace-pre-wrap break-words text-sm text-foreground">{event.description}</p>
        </section>
      )}
    </>
  );
}

function DetailRow({ icon, label, children }: { icon: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-3">
      <span className="mt-0.5 text-muted-foreground">{icon}</span>
      <div className="min-w-0 flex-1">
        <dt className="sr-only">{label}</dt>
        <dd className="min-w-0 text-foreground">{children}</dd>
      </div>
    </div>
  );
}
