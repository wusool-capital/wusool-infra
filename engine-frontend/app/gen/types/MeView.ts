// @ts-nocheck

/**
 * @description The signed-in person. Without a core row, profile fields are null and lists empty.
 * @type object
 */
export type MeView = {
  email: string;
  fullName?: string | (null | null);
  id: string;
  name: string;
  permissions?: string[];
  roles?: string[];
  slackUserId?: string | (null | null);
  timeZone?: string | (null | null);
  title?: string | (null | null);
  whatsapp?: string | (null | null);
};
