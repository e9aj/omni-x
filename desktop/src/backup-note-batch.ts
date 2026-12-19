export type BackupBatchItem = {
  note: { path: string; sha256: string; bytes: number };
  destination: string;
};

/** Preflight every destination, then stop at the first unverified create. */
export async function runBackupNoteBatch(
  items: BackupBatchItem[],
  preflight: (destinations: string[]) => Promise<void>,
  createAndVerify: (item: BackupBatchItem) => Promise<void>,
): Promise<{ completed: number; stopped: boolean }> {
  if (!items.length || items.length > 10 || new Set(items.map((item) => item.note.path)).size !== items.length) {
    throw new Error("Select one to ten distinct archived notes.");
  }
  let completed = 0;
  try {
    await preflight(items.map((item) => item.destination));
    for (const item of items) {
      await createAndVerify(item);
      ++completed;
    }
    return { completed, stopped: false };
  } catch {
    return { completed, stopped: true };
  }
}
