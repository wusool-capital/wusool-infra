// @ts-nocheck

import type { Options, Unwrappable, RequestResult } from '../.kubb/client'
import type { LogOutOptions, LogOutResponses } from '../types/LogOut'
import { client, withUnwrap, resolveThrowOnError } from '../.kubb/client'

/**
 * `POST /api/v1/auth/logout`
 * @summary Log Out
 */
export function logOut<ThrowOnError extends boolean = true>(options: Options<LogOutOptions, ThrowOnError> = {}): Unwrappable<RequestResult<LogOutResponses, ThrowOnError>> {
  const { client: apiClient = client, ...config } = options

  return withUnwrap(apiClient<LogOutResponses, ThrowOnError>({ method: 'POST', url: '/api/v1/auth/logout', ...config, throwOnError: resolveThrowOnError(config.throwOnError, true) }))
}
