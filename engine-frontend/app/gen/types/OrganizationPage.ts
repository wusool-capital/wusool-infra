// @ts-nocheck

import type { OrganizationView } from './OrganizationView'

export type OrganizationPage = {
  nextCursor: string | (null | null);
  rows: OrganizationView[];
};
