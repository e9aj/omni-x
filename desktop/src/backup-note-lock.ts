export type BackupNoteLock = { destination: string; sha256: string; bytes: number };
export type BackupNoteStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export const BACKUP_NOTE_LOCK_KEY = "omnix-backup-note-recovery-v1";
const hashPattern = /^[a-f0-9]{64}$/;

function validLock(value: unknown): value is BackupNoteLock {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const item = value as Record<string, unknown>;
  return Object.keys(item).sort().join(",") === "bytes,destination,sha256" &&
    typeof item.destination === "string" && item.destination.length > 0 && item.destination.length <= 400 &&
    !/[\u0000-\u001f\u007f]/u.test(item.destination) &&
    typeof item.sha256 === "string" && hashPattern.test(item.sha256) &&
    typeof item.bytes === "number" && Number.isInteger(item.bytes) && item.bytes >= 0 && item.bytes <= 500_000;
}

export function readBackupNoteLock(store: BackupNoteStore): BackupNoteLock | undefined {
  const raw = store.getItem(BACKUP_NOTE_LOCK_KEY);
  if (raw === null) return undefined;
  if (raw.length > 2_000) throw new Error("Recovery metadata is unreadable.");
  const value: unknown = JSON.parse(raw);
  if (!validLock(value)) throw new Error("Recovery metadata is unreadable.");
  return value;
}

export function saveBackupNoteLock(store: BackupNoteStore, lock: BackupNoteLock): void {
  if (!validLock(lock) || readBackupNoteLock(store)) throw new Error("An unresolved recovery already exists.");
  store.setItem(BACKUP_NOTE_LOCK_KEY, JSON.stringify(lock));
  const saved = readBackupNoteLock(store);
  if (!saved || saved.destination !== lock.destination || saved.sha256 !== lock.sha256 || saved.bytes !== lock.bytes) {
    throw new Error("Recovery metadata could not be saved.");
  }
}

export function clearBackupNoteLock(store: BackupNoteStore, lock: BackupNoteLock): void {
  const saved = readBackupNoteLock(store);
  if (!saved || saved.destination !== lock.destination || saved.sha256 !== lock.sha256 || saved.bytes !== lock.bytes) {
    throw new Error("Recovery metadata changed.");
  }
  store.removeItem(BACKUP_NOTE_LOCK_KEY);
  if (readBackupNoteLock(store)) throw new Error("Recovery metadata could not be cleared.");
}

export async function classifyBackupNoteReadback(lock: BackupNoteLock, value: unknown): Promise<"match" | "different"> {
  if (!validLock(lock) || !value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid readback.");
  const note = value as Record<string, unknown>;
  if (note.path !== lock.destination || typeof note.content !== "string" || !globalThis.crypto?.subtle) throw new Error("Invalid readback.");
  const bytes = new TextEncoder().encode(note.content);
  if (bytes.length > 5_000_000) throw new Error("Invalid readback.");
  if (bytes.length !== lock.bytes) return "different";
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const hash = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  return hash === lock.sha256 ? "match" : "different";
}

export function isMissingBackupNote(error: unknown): boolean {
  return error === "Brain note not found" || (error instanceof Error && error.message === "Brain note not found");
}
