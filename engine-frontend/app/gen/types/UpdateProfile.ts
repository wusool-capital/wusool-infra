// @ts-nocheck

import type { MeView } from './MeView'
import type { ProblemDetail } from './ProblemDetail'
import type { ProfilePatch } from './ProfilePatch'

export type UpdateProfileHeaders = {
  'if-match'?: string | (null | null);
};

/**
 * @description The signed-in person. Without a core row, profile fields are null and lists empty.
 * @type object
 */
export type UpdateProfileStatus200 = MeView;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus400 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus401 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus403 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus404 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus409 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus412 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus422 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus428 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus502 = ProblemDetail;

/**
 * @description RFC 9457 problem details; `code` is stable and meant for the Engine to branch on.
 * @type object
 */
export type UpdateProfileStatus503 = ProblemDetail;

/**
 * @description Only the fields sent change. `fullName` and `timeZone` cannot be cleared.
 * @type object
 */
export type UpdateProfileBody = ProfilePatch;

export type UpdateProfileOptions = {
  body: UpdateProfileBody;
  path?: never;
  query?: never;
  headers?: UpdateProfileHeaders;
};

export type UpdateProfileResponses = {
  '200': UpdateProfileStatus200;
  '400': UpdateProfileStatus400;
  '401': UpdateProfileStatus401;
  '403': UpdateProfileStatus403;
  '404': UpdateProfileStatus404;
  '409': UpdateProfileStatus409;
  '412': UpdateProfileStatus412;
  '422': UpdateProfileStatus422;
  '428': UpdateProfileStatus428;
  '502': UpdateProfileStatus502;
  '503': UpdateProfileStatus503;
};

/**
 * @description Union of all possible responses
 */
export type UpdateProfileResponse = UpdateProfileStatus200;
