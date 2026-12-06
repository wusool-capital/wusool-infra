'use client';

import Link from 'next/link';
import { CalendarDays } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Switch } from '@/components/ui/switch';
import { SettingsRow, SettingsSection } from '@/components/settings/SettingsSection';
import { useCalendarPreferences } from '@/hooks/useCalendarPreferences';
import { useAuth } from '@/hooks/useAuth';

export function CalendarSettings() {
  const { preferences, updatePreferences } = useCalendarPreferences();
  const { state: auth, signOut } = useAuth();

  return (
    <div className="space-y-8">
      <SettingsSection title="Google account" description="Scribe reads your calendar to show upcoming meetings. It never changes it.">
        {auth.status === 'signed_in' ? (
          <SettingsRow
            title={auth.user.name ?? auth.user.email}
            description={auth.user.name ? auth.user.email : 'Signed in with Google'}
            control={
              <Button size="sm" variant="outline" onClick={() => void signOut()}>
                Sign out
              </Button>
            }
          />
        ) : (
          <SettingsRow
            title={
              <span className="inline-flex items-center gap-2">
                <CalendarDays className="size-4 text-muted-foreground" aria-hidden />
                {auth.status === 'loading' ? 'Checking…' : 'Not signed in'}
              </span>
            }
            description="Sign in with Google to see today's and upcoming meetings on the home screen."
            control={
              <Button asChild size="sm" disabled={auth.status === 'loading'}>
                <Link href="/sign-in">Sign in with Google</Link>
              </Button>
            }
          />
        )}
      </SettingsSection>

      <SettingsSection title="Meetings">
        <SettingsRow
          htmlFor="start-notes-on-join"
          title="Start notes when I join"
          description="Joining a meeting from Scribe also starts recording, named after the meeting."
          control={
            <Switch
              id="start-notes-on-join"
              checked={preferences.startNotesOnJoin}
              onCheckedChange={(checked) => updatePreferences({ startNotesOnJoin: checked })}
            />
          }
        />
        <SettingsRow
          htmlFor="show-all-day-events"
          title="Show all-day events"
          description="List all-day events, such as holidays or offsites, with your meetings."
          control={
            <Switch
              id="show-all-day-events"
              checked={preferences.showAllDayEvents}
              onCheckedChange={(checked) => updatePreferences({ showAllDayEvents: checked })}
            />
          }
        />
      </SettingsSection>
    </div>
  );
}
