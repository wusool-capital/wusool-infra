const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** Readable default, e.g. "Meeting · 7 Nov, 18:22". Mirrors `default_meeting_title` in meeting_title.rs. */
export function defaultMeetingTitle(at: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `Meeting · ${at.getDate()} ${MONTHS[at.getMonth()]}, ${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

// Held in memory: the join flow and the recorder share one page, so nothing needs to survive a reload.
let pending: { title: string; setAt: number } | null = null;

// A start blocked by a missing model must not rename a recording made minutes later.
const PENDING_TITLE_TTL_MS = 60_000;

/** Names the next recording, e.g. after a calendar event, instead of the default title. */
export function setPendingMeetingTitle(title: string | null, now: number = Date.now()): void {
  const trimmed = title?.trim();
  pending = trimmed ? { title: trimmed, setAt: now } : null;
}

/** Returns the pending title once, then clears it. */
export function consumePendingMeetingTitle(now: number = Date.now()): string | null {
  const current = pending;
  pending = null;
  if (!current || now - current.setAt > PENDING_TITLE_TTL_MS) return null;
  return current.title;
}
