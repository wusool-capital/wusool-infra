import { Video, MapPin } from 'lucide-react';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { PROVIDER_LABELS, initials, personLabel } from '@/lib/calendar';
import { cn } from '@/lib/utils';
import type { CalendarAttendee, CalendarEvent } from '@/types/calendar';

const MAX_AVATARS = 3;

export function AttendeeStack({ attendees, className }: { attendees: CalendarAttendee[]; className?: string }) {
  const others = attendees.filter((attendee) => !attendee.isSelf && attendee.response !== 'declined');
  if (others.length === 0) return null;
  const shown = others.slice(0, MAX_AVATARS);
  const extra = others.length - shown.length;
  const names = others.map(personLabel).join(', ');

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <div className={cn('flex items-center -space-x-1.5', className)} aria-label={`With ${names}`}>
          {shown.map((attendee) => (
            <Avatar key={attendee.email} className="size-6 border-2 border-background">
              <AvatarFallback className="bg-muted text-[10px] font-medium text-muted-foreground">
                {initials(attendee)}
              </AvatarFallback>
            </Avatar>
          ))}
          {extra > 0 && (
            <span className="flex size-6 items-center justify-center rounded-full border-2 border-background bg-muted text-[10px] font-medium text-muted-foreground">
              +{extra}
            </span>
          )}
        </div>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs">{names}</TooltipContent>
    </Tooltip>
  );
}

/** Where the meeting happens: the call provider, else the room. */
export function MeetingPlace({ event, className }: { event: CalendarEvent; className?: string }) {
  if (event.provider) {
    return (
      <span className={cn('inline-flex min-w-0 items-center gap-1.5', className)}>
        <Video className="size-3.5 shrink-0" aria-hidden />
        <span className="truncate">{PROVIDER_LABELS[event.provider]}</span>
      </span>
    );
  }
  if (event.location) {
    return (
      <span className={cn('inline-flex min-w-0 items-center gap-1.5', className)}>
        <MapPin className="size-3.5 shrink-0" aria-hidden />
        <span className="truncate">{event.location}</span>
      </span>
    );
  }
  return null;
}
