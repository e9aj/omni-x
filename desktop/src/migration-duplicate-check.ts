import type { MigrationSavedNoteSource } from "./migration-saved-note-check";

export type MigrationDuplicateResult = {
  conversation_id: string; source_sha256: string; folder: string; matches: string[]; body_matches: string[];
  checked: number; skipped: number; complete: boolean; scope: "selected_folder_exact_note_and_generated_body";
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
      r.scope !== "selected_folder_exact_note_and_generated_body" || !count(r.checked) || !count(r.skipped) ||
      r.checked + r.skipped > 200 || r.complete !== (r.skipped === 0) ||
      !Array.isArray(r.matches) || r.matches.length > r.checked || !r.matches.every(validPath) ||
      !Array.isArray(r.body_matches) || !r.body_matches.every(validPath) ||
      r.matches.length + r.body_matches.length > r.checked ||
      new Set([...r.matches, ...r.body_matches]).size !== r.matches.length + r.body_matches.length) throw new Error("Duplicate review does not match the selected source and folder.");
  return r;
}

/** Read-only comparison of a freshly inspected source and a selected saved note. */
export function requireMigrationBodyReview(source: MigrationSavedNoteSource, fresh: unknown, path: string, note: unknown): string {
  const record = (value: unknown): value is Record<string, unknown> => !!value && typeof value === "object" && !Array.isArray(value);
  const body = (value: string): { text: string; digest: string } | null => {
    const match = /\n\n---\nSource export: `([^\n`]{1,2400})`\nSource SHA-256: `([a-f0-9]{64})`\n(?![\s\S])/u.exec(value);
    if (!match) return null;
    try {
      const pathValue: unknown = JSON.parse(match[1]);
      if (typeof pathValue !== "string" || !pathValue.length || pathValue.length > 400) return null;
      const quoted = JSON.stringify(pathValue).replace(/[\u007f-\uffff`]/gu, (char) => {
        if (char === "`") return "\\u0060";
        return char.split("").map((unit) => `\\u${unit.charCodeAt(0).toString(16).padStart(4, "0")}`).join("");
      });
      if (quoted !== match[1]) return null;
    } catch { return null; }
    return { text: value.slice(0, match.index), digest: match[2] };
  };
  if (!record(fresh) || fresh.conversation_id !== source.conversation_id || fresh.source_sha256 !== source.source_sha256 ||
      fresh.content !== source.content || typeof source.content !== "string" || source.content.length > 500_000 ||
      !record(note) || note.path !== path || typeof note.content !== "string" || note.content.length > 500_000 ||
      !/^[a-f0-9]{64}$/.test(source.source_sha256)) throw new Error("Source or note changed.");
  const expected = body(source.content), existing = body(note.content);
  if (!expected || !existing || expected.digest !== source.source_sha256 || expected.text !== existing.text || source.content === note.content) {
    throw new Error("The generated note body or provenance changed.");
  }
  return note.content;
}
