// @ts-nocheck

import type { Options, Unwrappable, RequestResult } from '../.kubb/client'
import type { DisconnectGoogleOptions, DisconnectGoogleResponses } from '../types/DisconnectGoogle'
import { client, withUnwrap, resolveThrowOnError } from '../.kubb/client'

/**
 * `DELETE /api/v1/connections/google`
 * @summary Disconnect Google
 */
export function disconnectGoogle<ThrowOnError extends boolean = true>(options: Options<DisconnectGoogleOptions, ThrowOnError> = {}): Unwrappable<RequestResult<DisconnectGoogleResponses, ThrowOnError>> {
  const { client: apiClient = client, ...config } = options

  return withUnwrap(apiClient<DisconnectGoogleResponses, ThrowOnError>({ method: 'DELETE', url: '/api/v1/connections/google', ...config, throwOnError: resolveThrowOnError(config.throwOnError, true) }))
}
