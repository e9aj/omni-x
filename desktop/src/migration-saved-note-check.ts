export type MigrationSavedNoteSource = { conversation_id: string; source_sha256: string; content: string };
export type MigrationSavedNoteResult = "exact_match" | "different";

/** Compare only an exact inspected source and authenticated note response. */
export function compareMigrationSavedNote(source: MigrationSavedNoteSource, fresh: unknown, path: string, note: unknown): MigrationSavedNoteResult {
  const validPath = typeof path === "string" && path.length > 0 && path.length <= 400 && !/[\u0000-\u001f\u007f]/u.test(path);
  const record = (value: unknown): value is Record<string, unknown> => !!value && typeof value === "object" && !Array.isArray(value);
  if (!validPath || !/^[a-f0-9]{64}$/.test(source.source_sha256) || typeof source.content !== "string" ||
      !source.content || source.content.length > 500_000 || !record(fresh) || fresh.conversation_id !== source.conversation_id ||
      fresh.source_sha256 !== source.source_sha256 || fresh.content !== source.content || !record(note) ||
      note.path !== path || typeof note.content !== "string" || !note.content || note.content.length > 500_000) {
    throw new Error("The exact source or saved Brain note could not be checked. Reinspect both before trying again.");
  }
  return note.content === fresh.content ? "exact_match" : "different";
}
