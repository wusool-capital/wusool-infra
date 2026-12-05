// @ts-nocheck

import type { GoogleConnectionView } from './GoogleConnectionView'
import type { HTTPValidationError } from './HTTPValidationError'
import type { ProblemDetail } from './ProblemDetail'

/**
 * @description Whether this person's Gmail and Calendar are connected. `enabled` is false until set up.
 * @type object
 */
export type GetGoogleConnectionStatus200 = GoogleConnectionView;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type GetGoogleConnectionStatus401 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type GetGoogleConnectionStatus403 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type GetGoogleConnectionStatus409 = ProblemDetail;

export type GetGoogleConnectionStatus422 = HTTPValidationError;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type GetGoogleConnectionStatus502 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type GetGoogleConnectionStatus503 = ProblemDetail;

export type GetGoogleConnectionOptions = {
  body?: never;
  path?: never;
  query?: never;
  headers?: never;
};

export type GetGoogleConnectionResponses = {
  '200': GetGoogleConnectionStatus200;
  '401': GetGoogleConnectionStatus401;
  '403': GetGoogleConnectionStatus403;
  '409': GetGoogleConnectionStatus409;
  '422': GetGoogleConnectionStatus422;
  '502': GetGoogleConnectionStatus502;
  '503': GetGoogleConnectionStatus503;
};

/**
 * @description Union of all possible responses
 */
export type GetGoogleConnectionResponse = GetGoogleConnectionStatus200;
