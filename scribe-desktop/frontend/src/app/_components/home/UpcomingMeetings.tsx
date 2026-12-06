import Link from 'next/link';
import { CalendarDays, CalendarX2, RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { groupByDay } from '@/lib/calendar';
import type { CalendarEvent } from '@/types/calendar';
import type { useUpcomingMeetings } from '@/hooks/useUpcomingMeetings';
import { useCalendarConnection } from '@/hooks/useCalendarConnection';
import { CONNECT_ERROR_MESSAGES } from '@/lib/calendarConnection';
import { MeetingRow } from './MeetingRow';

interface UpcomingMeetingsProps {
  state: ReturnType<typeof useUpcomingMeetings>['state'];
  meetings: CalendarEvent[];
  now: Date;
  onRetry: () => void;
  onOpen: (event: CalendarEvent) => void;
  onJoin: (event: CalendarEvent) => void;
}

export function UpcomingMeetings({ state, meetings, now, onRetry, onOpen, onJoin }: UpcomingMeetingsProps) {
  if (state.status === 'loading') {
    return (
      <div aria-busy="true" aria-label="Loading meetings" className="space-y-2">
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex items-center gap-4 px-3 py-2.5">
            <Skeleton className="h-9 w-1 rounded-full" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-4 w-1/2" />
              <Skeleton className="h-3 w-1/3" />
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (state.status === 'sign_in_required') {
    return (
      <EmptyPanel
        icon={<CalendarDays className="size-5" aria-hidden />}
        title="Sign in to see your meetings"
        body="Sign in with your Google account to see today's and upcoming meetings, and join them from Scribe."
        action={
          <Button asChild size="sm">
            <Link href="/sign-in">Sign in with Google</Link>
          </Button>
        }
      />
    );
  }

  if (state.status === 'not_connected') {
    return (
      <EmptyPanel
        icon={<CalendarDays className="size-5" aria-hidden />}
        title="Connect your Google Calendar"
        body="See today's and upcoming meetings here, and join them from Scribe."
        action={<ConnectCalendarAction />}
      />
    );
  }

  if (state.status === 'error') {
    return (
      <EmptyPanel
        icon={<CalendarX2 className="size-5" aria-hidden />}
        title={state.message}
        body="Check your connection and try again."
        action={
          <Button size="sm" variant="outline" onClick={onRetry}>
            <RefreshCw aria-hidden />
            Try again
          </Button>
        }
      />
    );
  }

  const groups = groupByDay(meetings, now);
  if (groups.length === 0) {
    return (
      <EmptyPanel
        icon={<CalendarDays className="size-5" aria-hidden />}
        title="Nothing coming up"
        body="Your calendar is clear. New meetings show up here automatically."
      />
    );
  }

  return (
    <div className="space-y-5">
      {groups.map((group) => (
        <section key={group.key} aria-labelledby={`day-${group.key}`}>
          <h3 id={`day-${group.key}`} className="px-3 pb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">
            {group.label}
          </h3>
          <ul className="space-y-0.5">
            {group.meetings.map((event) => (
              <MeetingRow key={event.id} event={event} now={now} onOpen={onOpen} onJoin={onJoin} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function EmptyPanel({ icon, title, body, action }: { icon: React.ReactNode; title: string; body: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-3 rounded-xl border border-dashed border-border px-5 py-6">
      <span className="flex size-9 items-center justify-center rounded-lg bg-muted text-muted-foreground">{icon}</span>
      <div>
        <p className="text-sm font-medium text-foreground">{title}</p>
        <p className="mt-1 max-w-md text-sm text-muted-foreground">{body}</p>
      </div>
      {action}
    </div>
  );
}

function ConnectCalendarAction() {
  const { waiting, error, connect } = useCalendarConnection();
  return (
    <div className="space-y-2">
      <Button size="sm" disabled={waiting} onClick={() => void connect()}>
        {waiting ? 'Finish in your browser…' : 'Connect Google Calendar'}
      </Button>
      {error && <p className="text-sm text-destructive">{CONNECT_ERROR_MESSAGES[error.code]}</p>}
    </div>
  );
}
