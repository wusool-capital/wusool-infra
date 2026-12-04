// @ts-nocheck

import type { PersonLookupView } from './PersonLookupView'

export type PersonLookupPage = {
  nextCursor: string | (null | null);
  rows: PersonLookupView[];
};
