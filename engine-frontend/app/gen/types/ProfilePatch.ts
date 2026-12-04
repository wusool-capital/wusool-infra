// @ts-nocheck

/**
 * @description Only the fields sent change. `fullName` and `timeZone` cannot be cleared.
 * @type object
 */
export type ProfilePatch = {
  fullName?: string | (null | null);
  timeZone?: string | (null | null);
  title?: string | (null | null);
  whatsapp?: string | (null | null);
};
