import { noteDigest } from "./migration-batch";
import { checkedMigrationSourcePage, validMigrationExportPath } from "./migration-source-comparison";
import { validateMigrationDestinations } from "./migration-destination-preflight";
import type { MigrationBatchReceiptPlan } from "./migration-batch-receipt-plan";

/** Recheck both sides of a differing receipt row before exposing local text. */
export async function inspectReceiptDifference(plan: MigrationBatchReceiptPlan, position: number,
  path: string, sourceHash: string, readPage: (offset: number) => Promise<unknown>,
  inspect: (path: string, id: string, hash: string) => Promise<unknown>,
  read: (path: string) => Promise<unknown>, isCurrent: () => boolean) {
  const current = () => { if (!isCurrent()) throw new Error("The receipt review changed."); };
  const entry = plan.entries.find(row => row.position === position);
  if (!entry || !Number.isSafeInteger(position) || position < 0 || position >= 10_000 ||
      !validMigrationExportPath(path) || !/^[a-f0-9]{64}$/.test(sourceHash) ||
      plan.source_sha256 !== sourceHash || !/^[a-f0-9]{64}$/.test(entry.content_sha256)) {
    throw new Error("Inspect the exact original export and receipt again.");
  }
  validateMigrationDestinations([entry.path]);
  current();
  const offset = Math.floor(position / 200) * 200;
  const page = checkedMigrationSourcePage(await readPage(offset), offset, sourceHash);
  current();
  const row = page.items.find(item => Number(item.id.split("@").at(-1)) === position);
  if (!row) throw new Error("The original conversation is unavailable.");
  const source = await inspect(path, row.id, sourceHash);
  current();
  if (!source || typeof source !== "object" || Array.isArray(source)) throw new Error("Invalid source.");
  const note = source as Record<string, unknown>;
  if (note.conversation_id !== row.id || note.source_sha256 !== sourceHash ||
      note.message_count !== entry.message_count || note.import_truncated !== entry.import_truncated ||
      typeof note.content !== "string" || !note.content || note.content.length > 500_000 ||
      await noteDigest(note.content) !== entry.content_sha256) throw new Error("The original note changed.");
  current();
  const saved = await read(entry.path);
  current();
  if (!saved || typeof saved !== "object" || Array.isArray(saved)) throw new Error("The saved note is unavailable.");
  const existing = saved as Record<string, unknown>;
  if (existing.path !== entry.path || typeof existing.content !== "string" || !existing.content ||
      existing.content.length > 500_000) throw new Error("The saved note could not be checked.");
  const existingHash = await noteDigest(existing.content);
  current();
  if (existingHash === entry.content_sha256) throw new Error("The saved note now matches. Verify the receipt again.");
  return { expected: note.content, existing: existing.content };
}
