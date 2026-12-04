// @ts-nocheck

import type { LogoutView } from './LogoutView'
import type { ProblemDetail } from './ProblemDetail'

export type LogOutStatus200 = LogoutView;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus400 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus401 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus403 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus404 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus409 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus412 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus422 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus428 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus502 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type LogOutStatus503 = ProblemDetail;

export type LogOutOptions = {
  body?: never;
  path?: never;
  query?: never;
  headers?: never;
};

export type LogOutResponses = {
  '200': LogOutStatus200;
  '400': LogOutStatus400;
  '401': LogOutStatus401;
  '403': LogOutStatus403;
  '404': LogOutStatus404;
  '409': LogOutStatus409;
  '412': LogOutStatus412;
  '422': LogOutStatus422;
  '428': LogOutStatus428;
  '502': LogOutStatus502;
  '503': LogOutStatus503;
};

/**
 * @description Union of all possible responses
 */
export type LogOutResponse = LogOutStatus200;
