import { auditRestoredMigrationBatch, type MigrationBatchReceiptPlan } from "./migration-batch-receipt-plan";

export type MigrationBatchRepairTarget = { path: string; offset: number; conversationId: string };

/**
 * Recheck one previously missing receipt entry before opening the existing
 * full-note review. This function never creates notes or releases recovery locks.
 */
export async function prepareMigrationBatchRepair(
  plan: MigrationBatchReceiptPlan, position: number, sourcePath: string, sourceHash: string,
  readPage: (offset: number) => Promise<unknown>,
  inspect: (path: string, id: string, sha256: string) => Promise<unknown>,
  read: (path: string) => Promise<unknown>, isCurrent: () => boolean,
): Promise<MigrationBatchRepairTarget> {
  if (!Number.isSafeInteger(position) || !Array.isArray(plan.entries)) throw new Error("Invalid receipt row.");
  const entry = plan.entries.find(item => item.position === position);
  if (!entry) throw new Error("The receipt row is unavailable.");
  let conversationId = "";
  const result = await auditRestoredMigrationBatch(
    { source_sha256: plan.source_sha256, entries: [entry] }, sourcePath, sourceHash, readPage,
    async (path, id, sha256) => {
      conversationId = id;
      return inspect(path, id, sha256);
    }, read, isCurrent,
  );
  if (!isCurrent() || result.length !== 1 || result[0].state !== "missing" || !conversationId) {
    throw new Error("The source or destination changed. Check the receipt again.");
  }
  return { path: entry.path, offset: Math.floor(position / 200) * 200, conversationId };
}
