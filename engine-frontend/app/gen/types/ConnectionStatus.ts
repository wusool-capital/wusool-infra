// @ts-nocheck

export const connectionStatus = {
  connected: 'connected',
  needs_attention: 'needs_attention',
  revoked: 'revoked',
} as const;

export type ConnectionStatusKey = (typeof connectionStatus)[keyof typeof connectionStatus];
