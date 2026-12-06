// Pure helpers for the in-app feedback form -- extracted from
// FeedbackDialog so they can be unit-tested without a DOM harness. The
// Rust command (`src-tauri/src/feedback/mod.rs::submit_feedback`) mirrors
// these caps and does its own validation too -- never trust the client
// alone.
//
// MAX_FEEDBACK_CHARS/FEEDBACK_CATEGORIES are kept in sync BY HAND with two
// other copies -- there is no shared codegen across these three languages.
// Changing a value here means also updating `src-tauri/src/feedback/mod.rs`'s
// `MAX_MESSAGE_CHARS`/`CATEGORIES` and
// `server/app/modules/meetings/api/schemas.py`'s
// `DesktopFeedbackRequest`/`FeedbackCategory`.

import { invoke } from '@tauri-apps/api/core';

export const MAX_FEEDBACK_CHARS = 4000;

export const FEEDBACK_CATEGORIES = [
  { value: 'bug', label: 'Bug' },
  { value: 'feature_request', label: 'Feature request' },
  { value: 'transcription_quality', label: 'Transcription quality' },
  { value: 'other', label: 'Other' },
] as const;

export type FeedbackCategory = (typeof FEEDBACK_CATEGORIES)[number]['value'];

export function canSubmitFeedback(form: {
  category: string;
  message: string;
  submitting: boolean;
}): boolean {
  if (form.submitting) return false;
  if (!form.category) return false;
  const trimmed = form.message.trim();
  if (trimmed.length === 0) return false;
  if (form.message.length > MAX_FEEDBACK_CHARS) return false;
  return true;
}

/** What Rust returns when nobody is signed in (auth::SIGN_IN_REQUIRED). */
export const SIGN_IN_REQUIRED = 'sign_in_required';

/** A desktop command's error, worded for a toast. */
export function describeError(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error);
  return message === SIGN_IN_REQUIRED ? 'Sign in to continue.' : message;
}

export async function submitFeedback(args: {
  category: string;
  message: string;
  contact: string;
}): Promise<void> {
  await invoke('submit_feedback', {
    category: args.category,
    message: args.message,
    contact: args.contact,
  });
}
