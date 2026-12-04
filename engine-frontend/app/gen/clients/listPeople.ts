// @ts-nocheck

import type { Options, Unwrappable, RequestResult } from '../.kubb/client'
import type { ListPeopleOptions, ListPeopleResponses } from '../types/ListPeople'
import { client, withUnwrap, resolveThrowOnError } from '../.kubb/client'

/**
 * `GET /api/v1/people`
 * @summary List People
 */
export function listPeople<ThrowOnError extends boolean = true>(options: Options<ListPeopleOptions, ThrowOnError> = {}): Unwrappable<RequestResult<ListPeopleResponses, ThrowOnError>> {
  const { client: apiClient = client, ...config } = options

  return withUnwrap(apiClient<ListPeopleResponses, ThrowOnError>({ method: 'GET', url: '/api/v1/people', ...config, throwOnError: resolveThrowOnError(config.throwOnError, true) }))
}
