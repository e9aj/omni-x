export type UnconfirmedScreenNote = { path: string; note_sha256: string; note_bytes: number };

const digestPattern = /^[a-f0-9]{64}$/;
// Reviewed text is bounded to 20,000 UTF-16 characters; four-byte UTF-8 text
// plus the fixed Brain note wrapper remains below this limit.
const maximumNoteBytes = 100_000;

function destinationKey(path: string): string {
  return path.normalize("NFC").toLocaleLowerCase("en-US");
}

export function screenNoteDestinationAvailable(path: string, uncertain: UnconfirmedScreenNote[], savedPath: string): boolean {
  if (!path) return false;
  const key = destinationKey(path);
  return (!savedPath || destinationKey(savedPath) !== key) &&
    !uncertain.some((note) => destinationKey(note.path) === key);
}

export async function fingerprintScreenNote(path: string, content: string): Promise<UnconfirmedScreenNote> {
  const bytes = new TextEncoder().encode(content);
  if (!path || !bytes.length || bytes.length > maximumNoteBytes || !globalThis.crypto?.subtle) {
    throw new Error("Local note verification is unavailable. No Brain note creation was attempted.");
  }
  const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return {
    path,
    note_sha256: Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join(""),
    note_bytes: bytes.length,
  };
}

export async function exactScreenNoteReadback(note: UnconfirmedScreenNote, value: unknown): Promise<boolean> {
  if (!note.path || !digestPattern.test(note.note_sha256) ||
      !Number.isInteger(note.note_bytes) || note.note_bytes < 1 || note.note_bytes > maximumNoteBytes ||
      !value || typeof value !== "object" || Array.isArray(value)) return false;
  const result = value as Record<string, unknown>;
  if (result.path !== note.path || typeof result.content !== "string" || !globalThis.crypto?.subtle) return false;
  const bytes = new TextEncoder().encode(result.content);
  if (bytes.length !== note.note_bytes) return false;
  const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("") === note.note_sha256;
}

export function isExplicitMissingScreenNote(error: unknown): boolean {
  return error === "Brain note not found" || (error instanceof Error && error.message === "Brain note not found");
}
