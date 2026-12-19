export type UnconfirmedMarkdownNote = { path: string; source_sha256: string; note_sha256: string; note_bytes: number };
export type MarkdownRecoveryStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export const MARKDOWN_RECOVERY_KEY = "omnix-markdown-note-recovery-v1";

const digest = /^[a-f0-9]{64}$/;

export function readMarkdownRecovery(store: MarkdownRecoveryStore): UnconfirmedMarkdownNote[] {
  const raw = store.getItem(MARKDOWN_RECOVERY_KEY);
  if (raw === null) return [];
  if (raw.length > 8_000) throw new Error("Markdown recovery metadata is unreadable.");
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Markdown recovery metadata is unreadable.");
  const record = value as Record<string, unknown>;
  if (Object.keys(record).sort().join(",") !== "notes,version" || record.version !== 1 ||
      !Array.isArray(record.notes) || record.notes.length > 10) throw new Error("Markdown recovery metadata is unreadable.");
  const notes: UnconfirmedMarkdownNote[] = [];
  for (const item of record.notes) {
    if (!item || typeof item !== "object" || Array.isArray(item)) throw new Error("Markdown recovery metadata is unreadable.");
    const note = item as Record<string, unknown>;
    if (Object.keys(note).sort().join(",") !== "note_bytes,note_sha256,path,source_sha256" ||
        typeof note.path !== "string" || !note.path || note.path.length > 400 || /[\u0000-\u001f\u007f]/u.test(note.path) ||
        typeof note.source_sha256 !== "string" || !digest.test(note.source_sha256) ||
        typeof note.note_sha256 !== "string" || !digest.test(note.note_sha256) ||
        typeof note.note_bytes !== "number" || !Number.isInteger(note.note_bytes) || note.note_bytes < 1 || note.note_bytes > 5_001_000 ||
        !markdownDestinationAvailable(note.path, notes)) throw new Error("Markdown recovery metadata is unreadable.");
    notes.push({ path: note.path, source_sha256: note.source_sha256, note_sha256: note.note_sha256, note_bytes: note.note_bytes });
  }
  return notes;
}

export function writeMarkdownRecovery(store: MarkdownRecoveryStore, notes: UnconfirmedMarkdownNote[]): void {
  if (notes.length > 10) throw new Error("Too many uncertain Markdown notes.");
  const payload = JSON.stringify({ version: 1, notes: notes.map((note) => ({ path: note.path, source_sha256: note.source_sha256, note_sha256: note.note_sha256, note_bytes: note.note_bytes })) });
  readMarkdownRecovery({ getItem: () => payload, setItem: () => undefined, removeItem: () => undefined });
  if (notes.length) store.setItem(MARKDOWN_RECOVERY_KEY, payload);
  else store.removeItem(MARKDOWN_RECOVERY_KEY);
}

export function markdownRecoveryMatches(left: UnconfirmedMarkdownNote[], right: UnconfirmedMarkdownNote[]): boolean {
  return left.length === right.length && left.every((note, index) =>
    note.path === right[index].path && note.source_sha256 === right[index].source_sha256 &&
    note.note_sha256 === right[index].note_sha256 && note.note_bytes === right[index].note_bytes);
}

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
