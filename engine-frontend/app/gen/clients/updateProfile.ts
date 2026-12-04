// @ts-nocheck

import type { Options, Unwrappable, RequestResult } from '../.kubb/client'
import type { UpdateProfileOptions, UpdateProfileResponses } from '../types/UpdateProfile'
import { client, withUnwrap, resolveThrowOnError } from '../.kubb/client'

/**
 * `PATCH /api/v1/me`
 * @summary Update Me
 */
export function updateProfile<ThrowOnError extends boolean = true>(options: Options<UpdateProfileOptions, ThrowOnError>): Unwrappable<RequestResult<UpdateProfileResponses, ThrowOnError>> {
  const { client: apiClient = client, ...config } = options

  return withUnwrap(apiClient<UpdateProfileResponses, ThrowOnError>({ method: 'PATCH', url: '/api/v1/me', contentType: { request: 'application/json' }, ...config, throwOnError: resolveThrowOnError(config.throwOnError, true) }))
}
