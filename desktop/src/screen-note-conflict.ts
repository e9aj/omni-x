import { exactScreenNoteReadback, type UnconfirmedScreenNote } from "./screen-note-recovery";

const MAX_REVIEW_BYTES = 100_000;
export type ScreenNoteConflict = { path: string; content: string; sha256: string };

/** Inspect an existing, different note without changing it or clearing its lock. */
export async function reviewScreenNoteConflict(note: UnconfirmedScreenNote, value: unknown): Promise<ScreenNoteConflict> {
  if (!value || typeof value !== "object" || Array.isArray(value) || !globalThis.crypto?.subtle) throw new Error("The existing note could not be reviewed.");
  const existing = value as Record<string, unknown>;
  if (existing.path !== note.path || typeof existing.content !== "string" || existing.content.length > MAX_REVIEW_BYTES) {
    throw new Error("The existing note could not be reviewed.");
  }
  const bytes = new TextEncoder().encode(existing.content);
  if (bytes.length > MAX_REVIEW_BYTES || !note.path || !/^[a-f0-9]{64}$/.test(note.note_sha256) ||
      !Number.isSafeInteger(note.note_bytes) || note.note_bytes < 1 || note.note_bytes > MAX_REVIEW_BYTES) {
    throw new Error("The existing note could not be reviewed.");
  }
  if (await exactScreenNoteReadback(note, value)) throw new Error("The existing note matches the attempted create. Use Check exact Brain note instead.");
  const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return { path: note.path, content: existing.content,
    sha256: Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("") };
}

/** Require the exact reviewed different note to still exist before releasing a lock. */
export async function requireCurrentScreenNoteConflict(note: UnconfirmedScreenNote, reviewed: ScreenNoteConflict, value: unknown): Promise<void> {
  const current = await reviewScreenNoteConflict(note, value);
  if (reviewed.path !== note.path || current.sha256 !== reviewed.sha256 || current.content !== reviewed.content) {
    throw new Error("The existing note changed. Review it again before releasing the lock.");
  }
}
