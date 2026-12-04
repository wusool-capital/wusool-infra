// @ts-nocheck

import type { Options, Unwrappable, RequestResult } from '../.kubb/client'
import type { ListOrganizationsOptions, ListOrganizationsResponses } from '../types/ListOrganizations'
import { client, withUnwrap, resolveThrowOnError } from '../.kubb/client'

/**
 * `GET /api/v1/organizations`
 * @summary List Organizations
 */
export function listOrganizations<ThrowOnError extends boolean = true>(options: Options<ListOrganizationsOptions, ThrowOnError> = {}): Unwrappable<RequestResult<ListOrganizationsResponses, ThrowOnError>> {
  const { client: apiClient = client, ...config } = options

  return withUnwrap(apiClient<ListOrganizationsResponses, ThrowOnError>({ method: 'GET', url: '/api/v1/organizations', ...config, throwOnError: resolveThrowOnError(config.throwOnError, true) }))
}
