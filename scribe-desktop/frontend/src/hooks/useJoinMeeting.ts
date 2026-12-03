import { useCallback } from 'react';
import { open } from '@tauri-apps/plugin-shell';
import { toast } from 'sonner';
import { RecordingStatus, useRecordingState } from '@/contexts/RecordingStateContext';
import { setPendingMeetingTitle } from '@/lib/meetingTitle';
import { useCalendarPreferences } from '@/hooks/useCalendarPreferences';
import Analytics from '@/lib/analytics';
import type { CalendarEvent } from '@/types/calendar';

export function useJoinMeeting(): {
  joinMeeting: (event: CalendarEvent) => Promise<void>;
  startNotes: (event: CalendarEvent) => void;
} {
  const { isRecording, status } = useRecordingState();
  const { preferences } = useCalendarPreferences();
  const isBusy = isRecording || status === RecordingStatus.STARTING;

  const startNotes = useCallback(
    (event: CalendarEvent) => {
      if (isBusy) {
        toast.info('Scribe is already recording', { description: 'Stop the current recording to start new notes.' });
        return;
      }
      setPendingMeetingTitle(event.title);
      // The home page's recorder listens for this, as it does for the sidebar's Start Recording.
      window.dispatchEvent(new CustomEvent('start-recording-from-sidebar'));
      Analytics.trackButtonClick('start_notes_from_calendar', 'home');
    },
    [isBusy]
  );

  const joinMeeting = useCallback(
    async (event: CalendarEvent) => {
      if (!event.joinUrl) return;
      try {
        await open(event.joinUrl);
      } catch (error) {
        console.error('Failed to open meeting link:', error);
        toast.error('Could not open the meeting link');
        return;
      }
      Analytics.trackButtonClick('join_meeting', 'home');
      if (preferences.startNotesOnJoin && !isBusy) startNotes(event);
    },
    [isBusy, preferences.startNotesOnJoin, startNotes]
  );

  return { joinMeeting, startNotes };
}
