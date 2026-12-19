import { validateMigrationDestinations } from "./migration-destination-preflight";
import { validBackupNote, verifyBackupNotePreviews, type BackupNote, type BackupNotePreview } from "./backup-note-preview";

export type BackupNoteConflict = {
  archived: BackupNotePreview;
  current: { path: string; content: string; bytes: number; sha256: string };
  identical: boolean;
};

/** Read both exact versions for local review. No write or overwrite is available here. */
export async function compareBackupNoteConflict(note: BackupNote, destination: string,
  readArchive: (note: BackupNote) => Promise<unknown>, readCurrent: (path: string) => Promise<unknown>): Promise<BackupNoteConflict> {
  if (!validBackupNote(note)) throw new Error("Invalid archived note.");
  validateMigrationDestinations([destination]);
  const response = await readArchive(note);
  const [archived] = await verifyBackupNotePreviews([note], { notes: [response] });
  const value = await readCurrent(destination);
  if (!value || typeof value !== "object" || Array.isArray(value) || !globalThis.crypto?.subtle) {
    throw new Error("The current note could not be verified.");
  }
  const current = value as Record<string, unknown>;
  if (current.path !== destination || typeof current.content !== "string" || current.content.length > 500_000) {
    throw new Error("The current note could not be verified within the local size limit.");
  }
  const bytes = new TextEncoder().encode(current.content);
  if (bytes.length > 500_000) throw new Error("The current note exceeds the local size limit.");
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const sha256 = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
  return { archived, current: { path: destination, content: current.content, bytes: bytes.length, sha256 },
    identical: sha256 === archived.sha256 && bytes.length === archived.bytes };
}
