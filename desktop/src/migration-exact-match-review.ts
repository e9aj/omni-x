import { compareMigrationSavedNote, type MigrationSavedNoteSource } from "./migration-saved-note-check";

/** Reopen an explicitly selected duplicate without changing notes or import locks. */
export async function reviewMigrationExactMatch(
  source: MigrationSavedNoteSource, path: string, matches: readonly string[],
  inspect: () => Promise<unknown>, read: (path: string) => Promise<unknown>, isCurrent: () => boolean,
): Promise<string> {
  if (!matches.includes(path) || !isCurrent()) throw new Error("The selected match is no longer current.");
  const fresh = await inspect();
  if (!isCurrent()) throw new Error("The selection changed.");
  // Validate source identity before reading the selected note.
  compareMigrationSavedNote(source, fresh, path, { path, content: source.content });
  const note = await read(path);
  if (!isCurrent()) throw new Error("The selection changed.");
  if (compareMigrationSavedNote(source, fresh, path, note) !== "exact_match") {
    throw new Error("The saved note no longer matches the source.");
  }
  return source.content;
}
