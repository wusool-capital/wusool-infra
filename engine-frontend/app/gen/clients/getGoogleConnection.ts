// @ts-nocheck

import type { Options, Unwrappable, RequestResult } from '../.kubb/client'
import type { GetGoogleConnectionOptions, GetGoogleConnectionResponses } from '../types/GetGoogleConnection'
import { client, withUnwrap, resolveThrowOnError } from '../.kubb/client'

/**
 * `GET /api/v1/connections/google`
 * @summary Get Google Connection
 */
export function getGoogleConnection<ThrowOnError extends boolean = true>(options: Options<GetGoogleConnectionOptions, ThrowOnError> = {}): Unwrappable<RequestResult<GetGoogleConnectionResponses, ThrowOnError>> {
  const { client: apiClient = client, ...config } = options

  return withUnwrap(apiClient<GetGoogleConnectionResponses, ThrowOnError>({ method: 'GET', url: '/api/v1/connections/google', ...config, throwOnError: resolveThrowOnError(config.throwOnError, true) }))
}
