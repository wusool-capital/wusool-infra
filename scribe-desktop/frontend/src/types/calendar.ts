import { z } from 'zod';

export const ConferenceProviderSchema = z.enum(['google_meet', 'zoom', 'teams', 'other']);
export type ConferenceProvider = z.infer<typeof ConferenceProviderSchema>;

export const AttendeeResponseSchema = z.enum(['accepted', 'declined', 'tentative', 'needs_action']);
export type AttendeeResponse = z.infer<typeof AttendeeResponseSchema>;

export const EventTypeSchema = z.enum(['default', 'focus_time', 'out_of_office', 'working_location']);
export type EventType = z.infer<typeof EventTypeSchema>;

export const CalendarPersonSchema = z.object({
  name: z.string().nullable(),
  email: z.string().email(),
});
export type CalendarPerson = z.infer<typeof CalendarPersonSchema>;

export const CalendarAttendeeSchema = CalendarPersonSchema.extend({
  response: AttendeeResponseSchema,
  isSelf: z.boolean(),
});
export type CalendarAttendee = z.infer<typeof CalendarAttendeeSchema>;

/** One upcoming meeting, as the planned Scribe calendar endpoint returns it (AZM-214). */
export const CalendarEventSchema = z
  .object({
    id: z.string().min(1),
    title: z.string(),
    start: z.coerce.date(),
    end: z.coerce.date(),
    isAllDay: z.boolean(),
    location: z.string().nullable(),
    joinUrl: z.string().url().nullable(),
    provider: ConferenceProviderSchema.nullable(),
    organizer: CalendarPersonSchema.nullable(),
    attendees: z.array(CalendarAttendeeSchema),
    description: z.string().nullable(),
    // Older servers send neither, so a plain event with no known reply.
    eventType: EventTypeSchema.default('default'),
    selfResponse: AttendeeResponseSchema.nullable().optional(),
  })
  .refine((event) => event.end >= event.start, { message: 'end must not be before start' });
export type CalendarEvent = z.infer<typeof CalendarEventSchema>;

/** What the `get_upcoming_meetings` command returns (src-tauri/src/calendar.rs). */
export const UpcomingMeetingsResultSchema = z.discriminatedUnion('status', [
  z.object({ status: z.literal('connected'), meetings: z.array(CalendarEventSchema) }),
  z.object({ status: z.literal('not_connected') }),
  z.object({ status: z.literal('sign_in_required') }),
]);
export type UpcomingMeetingsResult = z.infer<typeof UpcomingMeetingsResultSchema>;
