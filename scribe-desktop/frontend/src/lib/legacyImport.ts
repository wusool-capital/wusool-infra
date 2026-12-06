import { z } from 'zod';

/** Mirrors `LegacySource` in src-tauri/src/legacy_import.rs. */
export const LegacySourceSchema = z.object({
  id: z.string(),
  label: z.string(),
  meetingCount: z.number().int().nonnegative(),
  lastUsed: z.string().nullable(),
});
export type LegacySource = z.infer<typeof LegacySourceSchema>;
export const LegacySourcesSchema = z.array(LegacySourceSchema);

/** Mirrors `ImportError` in src-tauri/src/legacy_import.rs. */
export const ImportErrorSchema = z.object({
  code: z.enum(['not_empty', 'source_missing', 'copy_failed']),
  message: z.string().optional(),
});
export type ImportError = z.infer<typeof ImportErrorSchema>;

export function toImportError(raw: unknown): ImportError {
  const parsed = ImportErrorSchema.safeParse(raw);
  return parsed.success ? parsed.data : { code: 'copy_failed', message: String(raw) };
}

export const IMPORT_ERROR_MESSAGES: Record<ImportError['code'], string> = {
  not_empty: 'This app already has meetings, so nothing is copied into it.',
  source_missing: "That Scribe's data is no longer on this Mac.",
  copy_failed: "The meetings couldn't be copied. Nothing in either app was changed.",
};

export function meetingsLabel(count: number): string {
  return `${count} ${count === 1 ? 'meeting' : 'meetings'}`;
}
