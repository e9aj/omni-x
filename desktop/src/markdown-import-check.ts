import { exactMarkdownNoteReadback } from "./markdown-migration-recovery";
import { validateMigrationDestinations } from "./migration-destination-preflight";

export type MarkdownImportFingerprint = {
  source_sha256: string; note_sha256: string; note_bytes: number; characters: number;
};
export type MarkdownImportScope = { kind: "full" } | { kind: "pages"; first: number; last: number; pages?: number[] };
export type MarkdownImportCheck = "exact" | "different" | "missing" | "unavailable";
const digest = /^[a-f0-9]{64}$/;
const record = (value: unknown): value is Record<string, unknown> => !!value && typeof value === "object" && !Array.isArray(value);

function validScope(scope: MarkdownImportScope): boolean {
  if (scope.kind === "full") return true;
  if (scope.kind !== "pages" || !Number.isSafeInteger(scope.first) || !Number.isSafeInteger(scope.last) ||
      scope.first < 1 || scope.last < scope.first || scope.last > 625) return false;
  if (!scope.pages) return scope.last - scope.first < 10;
  return scope.pages.length > 0 && scope.pages.length <= 10 && scope.pages[0] === scope.first &&
    scope.pages.at(-1) === scope.last && scope.pages.every((page, index) =>
      Number.isSafeInteger(page) && (index === 0 || page > scope.pages![index - 1]));
}

/** Recheck a previously inspected source and its chosen Brain note, without changing either. */
export async function checkMarkdownImport(
  sourcePath: string, expected: MarkdownImportFingerprint, scope: MarkdownImportScope, destination: string,
  inspect: (path: string, sha: string, scope: MarkdownImportScope) => Promise<unknown>,
  read: (path: string) => Promise<unknown>, isCurrent: () => boolean = () => true,
): Promise<MarkdownImportCheck> {
  const current = () => { if (!isCurrent()) throw new Error("The review changed. Check again."); };
  if (!globalThis.crypto?.subtle) throw new Error("Local fingerprint verification is unavailable.");
  const parts = sourcePath.replaceAll("\\", "/").split("/");
  if (!sourcePath || sourcePath !== sourcePath.trim() || sourcePath.length > 400 ||
      !sourcePath.toLowerCase().endsWith(".md") || /[\u0000-\u001f\u007f:]/u.test(sourcePath) ||
      parts.some(part => !part || part === "." || part === "..") || !digest.test(expected.source_sha256) ||
      !digest.test(expected.note_sha256) || !Number.isSafeInteger(expected.note_bytes) ||
      expected.note_bytes < 1 || expected.note_bytes > 5_001_000 || !Number.isSafeInteger(expected.characters) ||
      expected.characters < 1 || expected.characters > 5_000_000 || !validScope(scope)) {
    throw new Error("The inspected Markdown source or scope is invalid.");
  }
  validateMigrationDestinations([destination]);
  current();
  const fresh = await inspect(sourcePath, expected.source_sha256, scope);
  current();
  if (!record(fresh) || fresh.source_sha256 !== expected.source_sha256 ||
      fresh.note_sha256 !== expected.note_sha256 || fresh.note_bytes !== expected.note_bytes ||
      fresh.characters !== expected.characters ||
      (scope.kind === "pages" && (fresh.first_page !== scope.first || fresh.last_page !== scope.last ||
        JSON.stringify(fresh.pages) !== JSON.stringify(scope.pages)))) {
    throw new Error("The source or selected pages changed. Inspect the source again.");
  }
  if (scope.kind === "pages" && (typeof fresh.content !== "string" ||
      !await exactMarkdownNoteReadback({ path: "source.md", source_sha256: expected.source_sha256,
        note_sha256: expected.note_sha256, note_bytes: expected.note_bytes }, { path: "source.md", content: fresh.content }))) {
    throw new Error("The selected note could not be verified.");
  }
  current();
  let note: unknown;
  try { note = await read(destination); }
  catch (error) {
    current();
    return error === "Brain note not found" || (error instanceof Error && error.message === "Brain note not found")
      ? "missing" : "unavailable";
  }
  current();
  if (!record(note) || note.path !== destination || typeof note.content !== "string" ||
      note.content.length > 5_001_000 || new TextEncoder().encode(note.content).length > 5_001_000) return "unavailable";
  const matches = await exactMarkdownNoteReadback({ path: destination, source_sha256: expected.source_sha256,
    note_sha256: expected.note_sha256, note_bytes: expected.note_bytes }, note);
  current();
  return matches ? "exact" : "different";
}
