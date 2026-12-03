import { Loader2, NotebookPen, Pause, Play, Square } from 'lucide-react';
import { formatElapsed } from '@/lib/formatElapsed';
import { cn } from '@/lib/utils';
import { PanelButton } from './PanelButton';
import { sendTrayAction, type TrayRecording } from './useTrayPanel';

const STATUS: Record<Exclude<TrayRecording, 'stopped'>, { label: string; busy: boolean }> = {
  starting: { label: 'Starting…', busy: true },
  recording: { label: 'Recording', busy: false },
  pausing: { label: 'Pausing…', busy: true },
  paused: { label: 'Paused', busy: false },
  resuming: { label: 'Resuming…', busy: true },
  stopping: { label: 'Saving…', busy: true },
};

interface RecordingCardProps {
  recording: Exclude<TrayRecording, 'stopped'>;
  elapsedSeconds: number | null;
  meetingName: string | null;
}

/** Replaces the agenda's top slot while Scribe is recording. */
export function RecordingCard({ recording, elapsedSeconds, meetingName }: RecordingCardProps) {
  const { label, busy } = STATUS[recording];
  const paused = recording === 'paused' || recording === 'resuming';
  const canControl = recording === 'recording' || recording === 'paused';

  return (
    <section aria-label="Current recording" className="mx-2 rounded-[10px] bg-muted/70 p-3">
      <div className="flex items-center justify-between gap-3">
        <span
          className={cn(
            'inline-flex items-center gap-1.5 text-[12px] font-medium',
            paused ? 'text-warning' : 'text-destructive'
          )}
        >
          {busy ? (
            <Loader2 className="size-3 animate-spin motion-reduce:animate-none" aria-hidden />
          ) : (
            <span className="relative flex size-2" aria-hidden>
              {!paused && (
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-destructive opacity-60 motion-reduce:animate-none" />
              )}
              <span className={cn('relative inline-flex size-2 rounded-full', paused ? 'bg-warning' : 'bg-destructive')} />
            </span>
          )}
          {label}
        </span>
        <span className="text-[20px] font-semibold leading-none tracking-tight tabular-nums" aria-label="Elapsed time">
          {elapsedSeconds === null ? '–:––' : formatElapsed(elapsedSeconds)}
        </span>
      </div>

      <p className="mt-1.5 truncate text-[13px] font-medium">{meetingName || 'Untitled meeting'}</p>

      <div className="mt-3 flex gap-1.5">
        {paused ? (
          <PanelButton
            variant="secondary"
            disabled={!canControl}
            onClick={() => sendTrayAction({ type: 'resume_recording' })}
          >
            <Play aria-hidden />
            Resume
          </PanelButton>
        ) : (
          <PanelButton
            variant="secondary"
            disabled={!canControl}
            onClick={() => sendTrayAction({ type: 'pause_recording' })}
          >
            <Pause aria-hidden />
            Pause
          </PanelButton>
        )}
        <PanelButton
          variant="danger"
          disabled={recording === 'stopping' || recording === 'starting'}
          onClick={() => sendTrayAction({ type: 'stop_recording' })}
        >
          <Square aria-hidden />
          Stop
        </PanelButton>
        <PanelButton
          variant="ghost"
          className="ml-auto"
          disabled={!canControl}
          onClick={() => sendTrayAction({ type: 'open_notepad' })}
        >
          <NotebookPen aria-hidden />
          Notepad
        </PanelButton>
      </div>
    </section>
  );
}
