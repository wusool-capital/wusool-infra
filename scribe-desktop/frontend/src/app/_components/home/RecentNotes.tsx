import { useRouter } from 'next/navigation';
import { format } from 'date-fns';
import { FileText, Mic } from 'lucide-react';
import { useSidebar, type CurrentMeeting } from '@/components/Sidebar/SidebarProvider';
import { recencyLabel } from '@/lib/calendar';

const MAX_NOTES = 12;

function durationLabel(seconds: number | null | undefined): string | null {
  if (!seconds || seconds < 60) return null;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function RecentNotes({ now }: { now: Date }) {
  const router = useRouter();
  const { meetings, setCurrentMeeting } = useSidebar();
  const recent = meetings.slice(0, MAX_NOTES);

  if (recent.length === 0) {
    return (
      <div className="flex items-center gap-3 rounded-xl border border-dashed border-border px-5 py-6 text-sm text-muted-foreground">
        <Mic className="size-4 shrink-0" aria-hidden />
        Your notes appear here after you record a meeting.
      </div>
    );
  }

  const groups = new Map<string, CurrentMeeting[]>();
  for (const meeting of recent) {
    const label = meeting.createdAt ? recencyLabel(new Date(meeting.createdAt), now) : 'Earlier';
    groups.set(label, [...(groups.get(label) ?? []), meeting]);
  }

  const openNote = (meeting: CurrentMeeting) => {
    setCurrentMeeting({ id: meeting.id, title: meeting.title });
    router.push(`/meeting-details?id=${meeting.id}`);
  };

  return (
    <div className="space-y-5">
      {[...groups.entries()].map(([label, notes]) => (
        <section key={label} aria-label={label}>
          <h3 className="px-3 pb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</h3>
          <ul className="space-y-0.5">
            {notes.map((meeting) => {
              const created = meeting.createdAt ? new Date(meeting.createdAt) : null;
              const duration = durationLabel(meeting.durationSeconds);
              return (
                <li key={meeting.id}>
                  <button
                    type="button"
                    onClick={() => openNote(meeting)}
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left outline-none transition-colors duration-150 hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                    <span className="min-w-0 flex-1 truncate text-sm text-foreground">{meeting.title || 'Untitled meeting'}</span>
                    <span className="shrink-0 text-xs tabular-nums text-muted-foreground">
                      {[duration, created ? format(created, label === 'Today' ? 'HH:mm' : 'd MMM') : null]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
