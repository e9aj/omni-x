export type UnconfirmedMarkdownNote = { path: string; source_sha256: string; note_sha256: string; note_bytes: number };

const digest = /^[a-f0-9]{64}$/;

export function markdownDestinationAvailable(path: string, uncertain: UnconfirmedMarkdownNote[]): boolean {
  const key = path.normalize("NFC").toLocaleLowerCase("en-US");
  return !!path && !uncertain.some((note) => note.path.normalize("NFC").toLocaleLowerCase("en-US") === key);
}

export async function exactMarkdownNoteReadback(note: UnconfirmedMarkdownNote, value: unknown): Promise<boolean> {
  if (!note.path || !digest.test(note.source_sha256) || !digest.test(note.note_sha256) ||
      !Number.isInteger(note.note_bytes) || note.note_bytes < 1 || note.note_bytes > 5_001_000 ||
      !value || typeof value !== "object" || Array.isArray(value)) return false;
  const result = value as Record<string, unknown>;
  if (result.path !== note.path || typeof result.content !== "string" || result.content.length > 5_001_000 || !globalThis.crypto?.subtle) return false;
  const bytes = new TextEncoder().encode(result.content);
  if (bytes.length !== note.note_bytes) return false;
  const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("") === note.note_sha256;
}
