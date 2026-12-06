import { useEffect, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { z } from 'zod';

/** Mirrors `AppChannel` in src-tauri/src/channel.rs: fixed when the app is built. */
export const AppChannelSchema = z.object({
  channel: z.enum(['dev', 'prod']),
  server_url: z.string().url(),
});
export type AppChannel = z.infer<typeof AppChannelSchema>;

export function useAppChannel(): AppChannel | null {
  const [channel, setChannel] = useState<AppChannel | null>(null);
  useEffect(() => {
    invoke('app_channel')
      .then((raw) => setChannel(AppChannelSchema.parse(raw)))
      .catch((error) => console.error('Failed to read the app channel:', error));
  }, []);
  return channel;
}
