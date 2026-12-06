'use client';

import { useMemo } from 'react';
import { Checkbox } from '@/components/ui/checkbox';
import { SettingsSection } from '@/components/settings/SettingsSection';
import { useCalendarPreferences } from '@/hooks/useCalendarPreferences';
import { useCalendarConnection } from '@/hooks/useCalendarConnection';
import { useUpcomingMeetings } from '@/hooks/useUpcomingMeetings';
import { DEFAULT_KINDS, KINDS, countByKind, type Kind } from '@/lib/calendarKinds';
import { cn } from '@/lib/utils';

interface KindRow {
  kind: Kind;
  title: string;
  hint?: string;
}

const GROUPS: { label: string; rows: KindRow[] }[] = [
  {
    label: 'Meetings',
    rows: [
      { kind: 'with_others', title: 'With other people', hint: 'Invites with at least one other person' },
      { kind: 'call_link', title: 'With a call link', hint: 'Your own events that have a Meet, Zoom or Teams link' },
    ],
  },
  {
    label: 'Your own time',
    rows: [
      { kind: 'just_you', title: 'Just you', hint: 'Blocks like "Gym" or "Lunch"' },
      { kind: 'all_day', title: 'All-day events', hint: 'Holidays, offsites' },
      { kind: 'focus_time', title: 'Focus time' },
      { kind: 'out_of_office', title: 'Out of office' },
      { kind: 'working_location', title: 'Working location' },
      { kind: 'declined', title: 'Declined', hint: 'Events you said no to' },
    ],
  },
];

/** Choose which kinds of calendar event appear in Coming up; changes apply at once. */
export function CalendarVisibility() {
  const { preferences, updatePreferences } = useCalendarPreferences();
  const { state: connection } = useCalendarConnection();
  const { state: calendar, now } = useUpcomingMeetings();

  const connected = connection.status === 'ready' && connection.connection.connected;
  const counts = useMemo(
    () => countByKind(calendar.status === 'connected' ? calendar.meetings : [], now),
    [calendar, now]
  );
  const kinds = preferences.kinds;
  const total = KINDS.reduce((sum, kind) => sum + counts[kind], 0);
  const shown = KINDS.reduce((sum, kind) => sum + (kinds[kind] ? counts[kind] : 0), 0);
  const changed = KINDS.some((kind) => kinds[kind] !== DEFAULT_KINDS[kind]);

  const setKind = (kind: Kind, on: boolean) => updatePreferences({ kinds: { ...kinds, [kind]: on } });

  return (
    <SettingsSection
      title="Show in Coming up"
      description={
        connected
          ? `Showing ${shown} of ${total} in the next 7 days`
          : 'Connect Google Calendar to choose what shows'
      }
    >
      <fieldset disabled={!connected} className={cn('px-5 py-3', !connected && 'opacity-60')}>
        <legend className="sr-only">Calendar events shown in Coming up</legend>
        {GROUPS.map((group) => (
          <div key={group.label} className="py-2">
            <p className="pb-1 text-xs font-medium text-muted-foreground">{group.label}</p>
            {group.rows.map((row) => {
              const id = `calendar-kind-${row.kind}`;
              return (
                <label
                  key={row.kind}
                  htmlFor={id}
                  className="flex min-h-11 cursor-pointer items-center gap-3 rounded-md px-2 -mx-2 transition-colors hover:bg-accent/50 has-[:disabled]:cursor-not-allowed has-[:disabled]:hover:bg-transparent"
                >
                  <Checkbox
                    id={id}
                    checked={kinds[row.kind]}
                    onCheckedChange={(checked) => setKind(row.kind, checked === true)}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium text-foreground">{row.title}</span>
                    {row.hint && <span className="block truncate text-xs text-muted-foreground">{row.hint}</span>}
                  </span>
                  {connected && (
                    <span className="shrink-0 text-xs tabular-nums text-muted-foreground" aria-label={`${counts[row.kind]} in the next 7 days`}>
                      {counts[row.kind]}
                    </span>
                  )}
                </label>
              );
            })}
          </div>
        ))}
        {changed && (
          <div className="flex justify-end pt-1">
            <button
              type="button"
              onClick={() => updatePreferences({ kinds: DEFAULT_KINDS })}
              className="rounded text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Reset to defaults
            </button>
          </div>
        )}
      </fieldset>
    </SettingsSection>
  );
}
