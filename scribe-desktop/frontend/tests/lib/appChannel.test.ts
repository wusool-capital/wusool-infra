import { describe, expect, mock, test } from 'bun:test';

mock.module('@tauri-apps/api/core', () => ({ invoke: async () => null }));

const { AppChannelSchema } = await import('../../src/hooks/useAppChannel');

describe('AppChannelSchema', () => {
  test('accepts what app_channel returns', () => {
    const parsed = AppChannelSchema.parse({ channel: 'dev', server_url: 'https://63-184-6-136.sslip.io' });
    expect(parsed.channel).toBe('dev');
  });

  test('refuses an unknown channel', () => {
    expect(AppChannelSchema.safeParse({ channel: 'beta', server_url: 'https://x.example' }).success).toBe(false);
  });
});
