export type BackupNote = { path: string; sha256: string; bytes: number };
export type BackupNotePreview = BackupNote & { content: string };

export function validBackupNote(note: unknown): note is BackupNote {
  if (!note || typeof note !== "object" || Array.isArray(note)) return false;
  const item = note as Partial<BackupNote>;
  return typeof item.path === "string" && item.path.length > 0 && item.path.length <= 400 &&
    typeof item.sha256 === "string" && /^[a-f0-9]{64}$/.test(item.sha256) &&
    Number.isSafeInteger(item.bytes) && item.bytes! >= 0 && item.bytes! <= 500_000;
}

/** Verify all selected content before exposing any preview for review. */
export async function verifyBackupNotePreviews(selected: BackupNote[], response: unknown): Promise<BackupNotePreview[]> {
  if (!selected.length || selected.length > 10 || !selected.every(validBackupNote) ||
      new Set(selected.map((note) => note.path)).size !== selected.length ||
      !response || typeof response !== "object" || Array.isArray(response)) throw new Error("Invalid note selection.");
  const notes = (response as { notes?: unknown }).notes;
  if (!Array.isArray(notes) || notes.length !== selected.length || !globalThis.crypto?.subtle) throw new Error("Invalid note previews.");
  const verified: BackupNotePreview[] = [];
  for (let index = 0; index < selected.length; index++) {
    const expected = selected[index], note: unknown = notes[index];
    if (!validBackupNote(note)) throw new Error("Invalid note preview.");
    const content = (note as Partial<BackupNotePreview>).content;
    if (note.path !== expected.path || note.sha256 !== expected.sha256 || note.bytes !== expected.bytes ||
        typeof content !== "string" || content.length > 500_000) throw new Error("The archived note changed.");
    const bytes = new TextEncoder().encode(content);
    if (bytes.length !== expected.bytes) throw new Error("The archived note size changed.");
    const hash = await globalThis.crypto.subtle.digest("SHA-256", bytes);
    const actual = Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
    if (actual !== expected.sha256) throw new Error("The archived note content changed.");
    verified.push({ path: note.path, sha256: note.sha256, bytes: note.bytes, content });
  }
  return verified;
}
