'use client';

import Link from 'next/link';
import { CalendarDays } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Switch } from '@/components/ui/switch';
import { SettingsRow, SettingsSection } from '@/components/settings/SettingsSection';
import { useCalendarPreferences } from '@/hooks/useCalendarPreferences';
import { useAuth } from '@/hooks/useAuth';
import { useCalendarConnection } from '@/hooks/useCalendarConnection';
import { CONNECT_ERROR_MESSAGES, needsRenewal } from '@/lib/calendarConnection';

export function CalendarSettings() {
  const { preferences, updatePreferences } = useCalendarPreferences();
  const { state: auth, signOut } = useAuth();

  return (
    <div className="space-y-8">
      <SettingsSection title="Google account" description="Scribe uses your Google Calendar to show and join upcoming meetings.">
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
        ) : null}
        {auth.status === 'signed_in' && <GoogleCalendarRow />}
        {auth.status !== 'signed_in' ? (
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
        ) : null}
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

function GoogleCalendarRow() {
  const { state, waiting, error, connect, disconnect, refresh } = useCalendarConnection();
  if (state.status === 'loading') {
    return <SettingsRow title="Google Calendar" description="Checking…" />;
  }
  if (state.status === 'error') {
    return (
      <SettingsRow
        title="Google Calendar"
        description={CONNECT_ERROR_MESSAGES[state.error.code]}
        control={
          <Button size="sm" variant="outline" onClick={() => void refresh()}>
            Try again
          </Button>
        }
      />
    );
  }
  const { connection } = state;
  // Off on this server: there is nothing to connect yet.
  if (!connection.enabled) return null;

  const errorLine = error ? <span className="text-destructive">{CONNECT_ERROR_MESSAGES[error.code]}</span> : null;
  if (connection.connected && !needsRenewal(connection)) {
    return (
      <SettingsRow
        title="Google Calendar"
        description={errorLine ?? `Connected as ${connection.email ?? 'your Google account'}`}
        control={
          <Button size="sm" variant="outline" onClick={() => void disconnect()}>
            Disconnect
          </Button>
        }
      />
    );
  }
  const renewing = needsRenewal(connection);
  return (
    <SettingsRow
      title="Google Calendar"
      description={
        errorLine ??
        (waiting
          ? 'Finish connecting in your browser, then come back here.'
          : renewing
            ? 'Google access needs renewing.'
            : 'Connect Google Calendar to see and join your real meetings.')
      }
      control={
        <Button size="sm" disabled={waiting} onClick={() => void connect()}>
          {waiting ? 'Waiting…' : renewing ? 'Reconnect' : 'Connect'}
        </Button>
      }
    />
  );
}
