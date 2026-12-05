// @ts-nocheck

import type { HTTPValidationError } from './HTTPValidationError'
import type { ProblemDetail } from './ProblemDetail'

export type DisconnectGoogleStatus204 = unknown;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type DisconnectGoogleStatus401 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type DisconnectGoogleStatus403 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type DisconnectGoogleStatus409 = ProblemDetail;

export type DisconnectGoogleStatus422 = HTTPValidationError;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type DisconnectGoogleStatus502 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type DisconnectGoogleStatus503 = ProblemDetail;

export type DisconnectGoogleOptions = {
  body?: never;
  path?: never;
  query?: never;
  headers?: never;
};

export type DisconnectGoogleResponses = {
  '204': DisconnectGoogleStatus204;
  '401': DisconnectGoogleStatus401;
  '403': DisconnectGoogleStatus403;
  '409': DisconnectGoogleStatus409;
  '422': DisconnectGoogleStatus422;
  '502': DisconnectGoogleStatus502;
  '503': DisconnectGoogleStatus503;
};

/**
 * @description Union of all possible responses
 */
export type DisconnectGoogleResponse = DisconnectGoogleStatus204;
