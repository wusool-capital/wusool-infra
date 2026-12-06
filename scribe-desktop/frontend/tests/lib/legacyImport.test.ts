import { describe, expect, test } from 'bun:test';
import { LegacySourcesSchema, meetingsLabel, toImportError } from '../../src/lib/legacyImport';

describe('legacy import results', () => {
  test('accepts what legacy_data_sources returns', () => {
    const sources = LegacySourcesSchema.parse([
      { id: 'com.wusool.scribe', label: 'WusoolScribe', meetingCount: 42, lastUsed: '2026-12-06T08:00:00+00:00' },
      { id: 'com.meetily.ai', label: 'Meetily', meetingCount: 1, lastUsed: null },
    ]);
    expect(sources.map((s) => s.meetingCount)).toEqual([42, 1]);
  });

  test('reads the typed refusals and falls back for anything else', () => {
    expect(toImportError({ code: 'not_empty' }).code).toBe('not_empty');
    expect(toImportError({ code: 'copy_failed', message: 'disk full' })).toEqual({
      code: 'copy_failed',
      message: 'disk full',
    });
    expect(toImportError('boom').code).toBe('copy_failed');
  });

  test('labels counts in plain words', () => {
    expect(meetingsLabel(1)).toBe('1 meeting');
    expect(meetingsLabel(3)).toBe('3 meetings');
  });
});
