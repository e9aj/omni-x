import type { MigrationSavedNoteSource } from "./migration-saved-note-check";

export type MigrationDuplicateResult = {
  conversation_id: string; source_sha256: string; folder: string; matches: string[];
  checked: number; skipped: number; complete: boolean; scope: "selected_folder_only_exact_note_content";
};

export function requireMigrationDuplicateResult(value: unknown, source: MigrationSavedNoteSource, folder: string): MigrationDuplicateResult {
  if (!value || typeof value !== "object") throw new Error("Invalid duplicate review.");
  const r = value as MigrationDuplicateResult;
  const count = (n: unknown): n is number => typeof n === "number" && Number.isSafeInteger(n) && n >= 0 && n <= 200;
  const validPath = (path: unknown): path is string => {
    if (typeof path !== "string" || path.length > 400 || /[\u0000-\u001f\u007f\\]/u.test(path) || !path.toLowerCase().endsWith(".md")) return false;
    const parts = path.split("/");
    return parts.every((part) => !!part && part !== "." && part !== "..") &&
      parts.slice(0, -1).join("/") === folder;
  };
  if (r.conversation_id !== source.conversation_id || r.source_sha256 !== source.source_sha256 ||
      !/^[a-f0-9]{64}$/.test(source.source_sha256) || r.folder !== folder ||
      r.scope !== "selected_folder_only_exact_note_content" || !count(r.checked) || !count(r.skipped) ||
      r.checked + r.skipped > 200 || r.complete !== (r.skipped === 0) ||
      !Array.isArray(r.matches) || r.matches.length > r.checked || !r.matches.every(validPath) ||
      new Set(r.matches).size !== r.matches.length) throw new Error("Duplicate review does not match the selected source and folder.");
  return r;
}
