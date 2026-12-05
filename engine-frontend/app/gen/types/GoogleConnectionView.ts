// @ts-nocheck

import type { ConnectionStatusKey } from './ConnectionStatus'

/**
 * @description Whether this person's Gmail and Calendar are connected. `enabled` is false until set up.
 * @type object
 */
export type GoogleConnectionView = {
  connected: boolean;
  connectedAt?: string | (null | null);
  email?: string | (null | null);
  enabled: boolean;
  issue?: string | (null | null);
  status?: ConnectionStatusKey | (null | null);
};
