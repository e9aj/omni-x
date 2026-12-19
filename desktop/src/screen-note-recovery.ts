export type UnconfirmedScreenNote = { path: string; note_sha256: string; note_bytes: number };
export type ScreenNoteRecoveryStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export const SCREEN_NOTE_RECOVERY_KEY = "omnix-screen-note-recovery-v1";

const digestPattern = /^[a-f0-9]{64}$/;
// Reviewed text is bounded to 20,000 UTF-16 characters; four-byte UTF-8 text
// plus the fixed Brain note wrapper remains below this limit.
const maximumNoteBytes = 100_000;

export function readScreenNoteRecovery(store: ScreenNoteRecoveryStore): UnconfirmedScreenNote[] {
  const raw = store.getItem(SCREEN_NOTE_RECOVERY_KEY);
  if (raw === null) return [];
  if (raw.length > 4_000) throw new Error("Screen note recovery metadata is unreadable.");
  const parsed: unknown = JSON.parse(raw);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Screen note recovery metadata is unreadable.");
  const record = parsed as Record<string, unknown>;
  if (record.version !== 1 || !Array.isArray(record.notes) || record.notes.length > 5 || Object.keys(record).sort().join(",") !== "notes,version") {
    throw new Error("Screen note recovery metadata is unreadable.");
  }
  const notes: UnconfirmedScreenNote[] = [];
  for (const value of record.notes) {
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Screen note recovery metadata is unreadable.");
    const note = value as Record<string, unknown>;
    if (Object.keys(note).sort().join(",") !== "note_bytes,note_sha256,path" ||
        typeof note.path !== "string" || !note.path || note.path.length > 400 || /[\u0000-\u001f\u007f]/u.test(note.path) ||
        typeof note.note_sha256 !== "string" || !digestPattern.test(note.note_sha256) ||
        typeof note.note_bytes !== "number" || !Number.isInteger(note.note_bytes) || note.note_bytes < 1 || note.note_bytes > maximumNoteBytes ||
        !screenNoteDestinationAvailable(note.path, notes, "")) throw new Error("Screen note recovery metadata is unreadable.");
    notes.push({ path: note.path, note_sha256: note.note_sha256, note_bytes: note.note_bytes });
  }
  return notes;
}

export function writeScreenNoteRecovery(store: ScreenNoteRecoveryStore, notes: UnconfirmedScreenNote[]): void {
  if (notes.length > 5) throw new Error("Too many uncertain Screen notes.");
  const clean = notes.map((note) => ({ path: note.path, note_sha256: note.note_sha256, note_bytes: note.note_bytes }));
  const payload = JSON.stringify({ version: 1, notes: clean });
  // Validate the exact serialised shape before touching durable storage.
  readScreenNoteRecovery({ getItem: () => payload, setItem: () => undefined, removeItem: () => undefined });
  if (notes.length) store.setItem(SCREEN_NOTE_RECOVERY_KEY, payload);
  else store.removeItem(SCREEN_NOTE_RECOVERY_KEY);
}

export function screenNoteRecoveryMatches(left: UnconfirmedScreenNote[], right: UnconfirmedScreenNote[]): boolean {
  return left.length === right.length && left.every((note, index) =>
    note.path === right[index].path && note.note_sha256 === right[index].note_sha256 && note.note_bytes === right[index].note_bytes);
}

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
