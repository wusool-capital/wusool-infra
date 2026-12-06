import { expect, test } from 'bun:test';
import { defaultMeetingTitle } from '../../src/lib/meetingTitle';

test('default meeting title is readable and matches the Rust format', () => {
  expect(defaultMeetingTitle(new Date(2026, 10, 7, 8, 5, 9))).toBe('Meeting · 7 Nov, 08:05');
});

test('a pending title names the next recording once, then the default returns', async () => {
  const { setPendingMeetingTitle, consumePendingMeetingTitle } = await import('../../src/lib/meetingTitle');
  setPendingMeetingTitle('  Weekly sync  ');
  expect(consumePendingMeetingTitle()).toBe('Weekly sync');
  expect(consumePendingMeetingTitle()).toBeNull();
  setPendingMeetingTitle('   ');
  expect(consumePendingMeetingTitle()).toBeNull();
});

test('a stale pending title is dropped', async () => {
  const { setPendingMeetingTitle, consumePendingMeetingTitle } = await import('../../src/lib/meetingTitle');
  setPendingMeetingTitle('Board review', 0);
  expect(consumePendingMeetingTitle(61_000)).toBeNull();
});

test('a calendar title carries the day, in the default title style', async () => {
  const { datedMeetingTitle } = await import('../../src/lib/meetingTitle');
  expect(datedMeetingTitle('Weekly Engineering Catchup', new Date(2026, 11, 6, 16, 30))).toBe(
    'Weekly Engineering Catchup · 6 Dec'
  );
});
