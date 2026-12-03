import { invoke } from '@tauri-apps/api/core';
import { UpcomingMeetingsResultSchema, type UpcomingMeetingsResult } from '@/types/calendar';

/**
 * Upcoming meetings for the person, from the Scribe server (GET /desktop/calendar/upcoming),
 * read through the Rust core with the Scribe Push URL and key. The dev server answers with
 * sample meetings until Google Calendar is connected; production answers "not connected".
 */
export async function getUpcomingMeetings(): Promise<UpcomingMeetingsResult> {
  return UpcomingMeetingsResultSchema.parse(await invoke('get_upcoming_meetings'));
}
