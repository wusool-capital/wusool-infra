// @ts-nocheck

import type { OrganizationPage } from './OrganizationPage'
import type { ProblemDetail } from './ProblemDetail'

export type ListOrganizationsQuery = {
  /**
   * @maxLength 200
   * @default ''
   * @type string | undefined
   */
  q?: string;
  cursor?: string | (null | null);
  /**
   * @minimum 1
   * @maximum 100
   * @default 25
   * @type integer | undefined
   */
  limit?: number;
  /**
   * @default 'name'
   * @type string | undefined
   */
  sort?: 'name';
};

export type ListOrganizationsStatus200 = OrganizationPage;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus400 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus401 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus403 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus404 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus409 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus412 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus422 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus428 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus502 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListOrganizationsStatus503 = ProblemDetail;

export type ListOrganizationsOptions = {
  body?: never;
  path?: never;
  query?: ListOrganizationsQuery;
  headers?: never;
};

export type ListOrganizationsResponses = {
  '200': ListOrganizationsStatus200;
  '400': ListOrganizationsStatus400;
  '401': ListOrganizationsStatus401;
  '403': ListOrganizationsStatus403;
  '404': ListOrganizationsStatus404;
  '409': ListOrganizationsStatus409;
  '412': ListOrganizationsStatus412;
  '422': ListOrganizationsStatus422;
  '428': ListOrganizationsStatus428;
  '502': ListOrganizationsStatus502;
  '503': ListOrganizationsStatus503;
};

/**
 * @description Union of all possible responses
 */
export type ListOrganizationsResponse = ListOrganizationsStatus200;
