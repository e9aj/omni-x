import type { BackupBatchItem } from "./backup-note-batch";
import { validBackupNote, type BackupNote } from "./backup-note-preview";
import { validateMigrationDestinations } from "./migration-destination-preflight";

export const BACKUP_PLAN_FILE_LIMIT = 16_384;
const FORMAT = "omnix-backup-note-plan-v1";

/** A plan contains destination hints and authenticated note metadata only. */
export function validateBackupPlan(items: BackupBatchItem[], listing: BackupNote[]): BackupBatchItem[] {
  if (!Array.isArray(items) || !Array.isArray(listing) || items.length < 1 || items.length > 10 ||
      listing.length > 1000 || !listing.every(validBackupNote) ||
      new Set(listing.map(note => note.path)).size !== listing.length) throw new Error("Invalid recovery plan or archive listing.");
  validateMigrationDestinations(items.map(item => item.destination));
  if (items.some(item => /[\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u.test(item.destination))) {
    throw new Error("A destination contains invisible formatting characters.");
  }
  const seen = new Set<string>();
  return items.map(item => {
    const note = item.note;
    if (!validBackupNote(note) || /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u.test(note.path) ||
        seen.has(note.path) || listing.filter(entry => entry.path === note.path &&
          entry.sha256 === note.sha256 && entry.bytes === note.bytes).length !== 1) {
      throw new Error("A planned note does not match the authenticated archive listing.");
    }
    seen.add(note.path);
    return { note: { path: note.path, sha256: note.sha256, bytes: note.bytes }, destination: item.destination };
  });
}

export function exportBackupPlan(items: BackupBatchItem[], listing: BackupNote[]): string {
  const clean = validateBackupPlan(items, listing);
  return JSON.stringify({ format: FORMAT, items: clean }, null, 2) + "\n";
}

export function importBackupPlan(text: string, listing: BackupNote[]): BackupBatchItem[] {
  if (typeof text !== "string" || text.length > BACKUP_PLAN_FILE_LIMIT) throw new Error("The recovery plan exceeds 16 KB.");
  let value: unknown;
  try { value = JSON.parse(text); } catch { throw new Error("The recovery plan is not valid JSON."); }
  // The app's canonical output also rules out duplicate JSON keys.
  if (JSON.stringify(value, null, 2) !== text.replace(/\r\n/g, "\n").trimEnd() ||
      !value || typeof value !== "object" || Array.isArray(value)) throw new Error("Choose an unchanged OMNI-X recovery plan.");
  const root = value as Record<string, unknown>;
  if (Object.keys(root).sort().join(",") !== "format,items" || root.format !== FORMAT || !Array.isArray(root.items)) {
    throw new Error("Unsupported recovery plan.");
  }
  for (const raw of root.items) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid recovery plan item.");
    const item = raw as Record<string, unknown>;
    if (Object.keys(item).sort().join(",") !== "destination,note" || typeof item.destination !== "string" ||
        !item.note || typeof item.note !== "object" || Array.isArray(item.note) ||
        Object.keys(item.note).sort().join(",") !== "bytes,path,sha256" || !validBackupNote(item.note)) {
      throw new Error("Invalid recovery plan item.");
    }
  }
  return validateBackupPlan(root.items as BackupBatchItem[], listing);
}
