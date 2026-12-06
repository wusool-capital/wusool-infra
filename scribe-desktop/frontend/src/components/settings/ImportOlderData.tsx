'use client';

import { useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { relaunch } from '@tauri-apps/plugin-process';
import { format } from 'date-fns';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { SettingsRow } from '@/components/settings/SettingsSection';
import { useSidebar } from '@/components/Sidebar/SidebarProvider';
import {
  IMPORT_ERROR_MESSAGES,
  LegacySourcesSchema,
  meetingsLabel,
  toImportError,
  type LegacySource,
} from '@/lib/legacyImport';

type Phase = { kind: 'idle' } | { kind: 'finding' } | { kind: 'found'; sources: LegacySource[] } | { kind: 'copying' };

/** Copies meetings from another Scribe on this Mac into this app while it's still empty. */
export function ImportOlderData() {
  const { meetings } = useSidebar();
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' });
  const [confirming, setConfirming] = useState<LegacySource | null>(null);
  const [error, setError] = useState<string | null>(null);
  const hasMeetings = meetings.length > 0;

  const find = async () => {
    setError(null);
    setPhase({ kind: 'finding' });
    try {
      setPhase({ kind: 'found', sources: LegacySourcesSchema.parse(await invoke('legacy_data_sources')) });
    } catch (raw) {
      setError(IMPORT_ERROR_MESSAGES[toImportError(raw).code]);
      setPhase({ kind: 'idle' });
    }
  };

  const copy = async (source: LegacySource) => {
    setConfirming(null);
    setError(null);
    setPhase({ kind: 'copying' });
    try {
      await invoke('import_legacy_data', { id: source.id });
    } catch (raw) {
      setError(IMPORT_ERROR_MESSAGES[toImportError(raw).code]);
      setPhase({ kind: 'idle' });
      return;
    }
    try {
      // The copy is swapped in at launch, before the database opens.
      await invoke('prepare_relaunch');
      await relaunch();
    } catch {
      // The copy is staged already; only the restart failed.
      setError('The meetings are copied. Quit and reopen Scribe to see them.');
      setPhase({ kind: 'idle' });
    }
  };

  const busy = phase.kind === 'finding' || phase.kind === 'copying';

  return (
    <SettingsRow
      title="Bring in meetings from another Scribe"
      description={
        hasMeetings
          ? IMPORT_ERROR_MESSAGES.not_empty
          : 'Copies meetings, transcripts and notes from another Scribe app on this Mac. Audio stays where it is.'
      }
      control={
        <Button size="sm" variant="outline" onClick={find} disabled={busy || hasMeetings}>
          {phase.kind === 'finding' && <Loader2 className="animate-spin" aria-hidden />}
          Find older Scribe data
        </Button>
      }
    >
      {phase.kind === 'found' && phase.sources.length === 0 && (
        <p className="text-sm text-muted-foreground">No older Scribe data on this Mac.</p>
      )}
      {phase.kind === 'found' && phase.sources.length > 0 && (
        <ul className="divide-y divide-border rounded-md border border-border">
          {phase.sources.map((source) => (
            <li key={source.id} className="flex items-center justify-between gap-4 px-3 py-2.5">
              <div className="min-w-0">
                <p className="text-sm font-medium text-foreground">{source.label}</p>
                <p className="text-xs text-muted-foreground">
                  {meetingsLabel(source.meetingCount)}
                  {source.lastUsed && ` · last used ${format(new Date(source.lastUsed), 'd MMM')}`}
                </p>
              </div>
              <Button size="sm" onClick={() => setConfirming(source)} disabled={busy || hasMeetings}>
                Copy into this app
              </Button>
            </li>
          ))}
        </ul>
      )}
      {phase.kind === 'copying' && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground" aria-live="polite">
          <Loader2 className="size-4 animate-spin" aria-hidden />
          Copying meetings. Scribe restarts when it's done.
        </p>
      )}
      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      <AlertDialog open={confirming !== null} onOpenChange={(open) => !open && setConfirming(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Copy meetings from {confirming?.label}?</AlertDialogTitle>
            <AlertDialogDescription>
              Copies {confirming ? meetingsLabel(confirming.meetingCount) : 'the meetings'}. Audio stays where it is.
              Scribe restarts when done. {confirming?.label} keeps its own copy.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => confirming && copy(confirming)}>Copy and restart</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </SettingsRow>
  );
}
