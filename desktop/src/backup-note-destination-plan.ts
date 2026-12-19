import { validateMigrationDestinations } from "./migration-destination-preflight";
import { classifyBackupNoteReadback, isMissingBackupNote } from "./backup-note-lock";
import type { BackupBatchItem } from "./backup-note-batch";

export type BackupDestinationStatus = "missing" | "identical" | "different";
export type BackupDestinationPlan = { destination: string; sha256: string; bytes: number; status: BackupDestinationStatus };

/** Read-only review. Unknown destinations never become permission to create. */
export async function planBackupNoteDestinations(
  items: BackupBatchItem[], readNote: (path: string) => Promise<unknown>,
): Promise<BackupDestinationPlan[]> {
  validateMigrationDestinations(items.map((item) => item.destination));
  const plan: BackupDestinationPlan[] = [];
  for (const { destination, note } of items) {
    if (!/^[a-f0-9]{64}$/u.test(note.sha256) || !Number.isSafeInteger(note.bytes) ||
        note.bytes < 0 || note.bytes > 500_000) throw new Error("Invalid archived note metadata.");
    const entry = { destination, sha256: note.sha256, bytes: note.bytes };
    let value: unknown;
    try { value = await readNote(destination); }
    catch (error) {
      if (!isMissingBackupNote(error)) throw new Error("A destination could not be checked.");
      plan.push({ ...entry, status: "missing" });
      continue;
    }
    const result = await classifyBackupNoteReadback(entry, value);
    plan.push({ ...entry, status: result === "match" ? "identical" : "different" });
  }
  return plan;
}

/** Require the same exact plan on execution, with no conflicting entries. */
export function matchesReviewedBackupPlan(reviewed: BackupDestinationPlan[], current: BackupDestinationPlan[]): boolean {
  return reviewed.length > 0 && reviewed.length === current.length && current.every((entry, index) => {
    const previous = reviewed[index];
    return entry.status !== "different" && previous.destination === entry.destination &&
      previous.sha256 === entry.sha256 && previous.bytes === entry.bytes && previous.status === entry.status;
  });
}
