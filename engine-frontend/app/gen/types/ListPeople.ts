// @ts-nocheck

import type { PersonLookupPage } from './PersonLookupPage'
import type { ProblemDetail } from './ProblemDetail'

export type ListPeopleQuery = {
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

export type ListPeopleStatus200 = PersonLookupPage;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus400 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus401 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus403 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus404 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus409 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus412 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus422 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus428 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus502 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type ListPeopleStatus503 = ProblemDetail;

export type ListPeopleOptions = {
  body?: never;
  path?: never;
  query?: ListPeopleQuery;
  headers?: never;
};

export type ListPeopleResponses = {
  '200': ListPeopleStatus200;
  '400': ListPeopleStatus400;
  '401': ListPeopleStatus401;
  '403': ListPeopleStatus403;
  '404': ListPeopleStatus404;
  '409': ListPeopleStatus409;
  '412': ListPeopleStatus412;
  '422': ListPeopleStatus422;
  '428': ListPeopleStatus428;
  '502': ListPeopleStatus502;
  '503': ListPeopleStatus503;
};

/**
 * @description Union of all possible responses
 */
export type ListPeopleResponse = ListPeopleStatus200;
