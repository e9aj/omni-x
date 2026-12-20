import { noteDigest } from "./migration-batch";
import { auditMigrationBatch, type MigrationBatchReceipt } from "./migration-batch-audit";
import { validateMigrationDestinations } from "./migration-destination-preflight";
import { checkedMigrationSourcePage, validMigrationExportPath } from "./migration-source-comparison";

const FORMAT = "omnix-migration-batch-receipt";
const HASH = /^[a-f0-9]{64}$/;
export const MIGRATION_BATCH_RECEIPT_LIMIT = 32_768;
type Entry = { path: string; position: number; content_sha256: string; message_count: number; import_truncated: boolean };
export type MigrationBatchReceiptPlan = { source_sha256: string; entries: Entry[] };

function position(id: string): number {
  const match = typeof id === "string" && id.length <= 220 && /^.+@(0|[1-9]\d{0,3})$/.exec(id);
  if (!match || /[\u0000-\u001f\u007f]/u.test(id)) throw new Error("Invalid conversation position.");
  return Number(match[1]);
}

function checkedPlan(value: unknown): MigrationBatchReceiptPlan {
  const invalid = (): never => { throw new Error("Invalid batch receipt."); };
  if (!value || typeof value !== "object" || Array.isArray(value)) return invalid();
  const plan = value as MigrationBatchReceiptPlan;
  if (Object.keys(plan).sort().join(",") !== "entries,source_sha256" || typeof plan.source_sha256 !== "string" ||
      !HASH.test(plan.source_sha256) || !Array.isArray(plan.entries) || !plan.entries.length || plan.entries.length > 10) return invalid();
  let previous = -1;
  const entries = plan.entries.map(entry => {
    if (!entry || typeof entry !== "object" || Array.isArray(entry) ||
        Object.keys(entry).sort().join(",") !== "content_sha256,import_truncated,message_count,path,position" ||
        typeof entry.path !== "string" || !Number.isSafeInteger(entry.position) || entry.position <= previous || entry.position >= 10_000 ||
        typeof entry.content_sha256 !== "string" || !HASH.test(entry.content_sha256) ||
        !Number.isInteger(entry.message_count) || entry.message_count < 1 || entry.message_count > 100 ||
        typeof entry.import_truncated !== "boolean") return invalid();
    previous = entry.position;
    return { path: entry.path, position: entry.position, content_sha256: entry.content_sha256,
      message_count: entry.message_count, import_truncated: entry.import_truncated };
  });
  validateMigrationDestinations(entries.map(entry => entry.path));
  return { source_sha256: plan.source_sha256, entries };
}

/** Create an explicitly exportable metadata receipt, excluding source IDs, paths and text. */
export async function encodeMigrationBatchReceipt(source: string, receipts: MigrationBatchReceipt[]): Promise<string> {
  if (!HASH.test(source) || !Array.isArray(receipts) || receipts.some(item => item.source_sha256 !== source)) {
    throw new Error("Invalid batch receipt.");
  }
  const plan = checkedPlan({ source_sha256: source, entries: receipts.map(item => ({
    path: item.path, position: position(item.conversation_id), content_sha256: item.content_sha256,
    message_count: item.message_count, import_truncated: item.import_truncated,
  })).sort((a, b) => a.position - b.position) });
  const sha256 = await noteDigest(`${FORMAT}:1\n${JSON.stringify(plan)}`);
  const text = JSON.stringify({ format: FORMAT, version: 1, plan, sha256 }, null, 2);
  if (new TextEncoder().encode(text).length > MIGRATION_BATCH_RECEIPT_LIMIT) throw new Error("Batch receipt exceeds the file limit.");
  return text;
}

export async function decodeMigrationBatchReceipt(bytes: Uint8Array): Promise<MigrationBatchReceiptPlan> {
  if (!bytes.length || bytes.length > MIGRATION_BATCH_RECEIPT_LIMIT) throw new Error("Batch receipt exceeds the file limit or is empty.");
  let value: unknown;
  try { value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)); }
  catch { throw new Error("Batch receipt must be valid UTF-8 JSON."); }
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid batch receipt.");
  const envelope = value as Record<string, unknown>;
  if (Object.keys(envelope).sort().join(",") !== "format,plan,sha256,version" || envelope.format !== FORMAT ||
      envelope.version !== 1 || typeof envelope.sha256 !== "string" || !HASH.test(envelope.sha256)) throw new Error("Invalid batch receipt.");
  const plan = checkedPlan(envelope.plan);
  if (await noteDigest(`${FORMAT}:1\n${JSON.stringify(plan)}`) !== envelope.sha256) throw new Error("Batch receipt integrity did not match.");
  return plan;
}

/** Reconstruct IDs from the exact inspected export, then perform the existing read-only audit. */
export async function auditRestoredMigrationBatch(input: MigrationBatchReceiptPlan, sourcePath: string, sourceHash: string,
  readPage: (offset: number) => Promise<unknown>,
  inspect: (path: string, id: string, sha256: string) => Promise<unknown>,
  read: (path: string) => Promise<unknown>, isCurrent: () => boolean): Promise<Awaited<ReturnType<typeof auditMigrationBatch>>> {
  const plan = checkedPlan(input);
  const current = () => { if (!isCurrent()) throw new Error("The batch receipt review changed."); };
  if (!validMigrationExportPath(sourcePath) || !HASH.test(sourceHash) || sourceHash !== plan.source_sha256) {
    throw new Error("Inspect the exact original local export first.");
  }
  const pages = new Map<number, ReturnType<typeof checkedMigrationSourcePage>>();
  const receipts: MigrationBatchReceipt[] = [];
  for (const entry of plan.entries) {
    current();
    const offset = Math.floor(entry.position / 200) * 200;
    let page = pages.get(offset);
    if (!page) {
      page = checkedMigrationSourcePage(await readPage(offset), offset, sourceHash);
      current(); pages.set(offset, page);
    }
    const item = page.items.find(row => position(row.id) === entry.position);
    if (!item) throw new Error("A receipt conversation could not be located.");
    receipts.push({ path: entry.path, conversation_id: item.id, source_sha256: sourceHash,
      content_sha256: entry.content_sha256, message_count: entry.message_count, import_truncated: entry.import_truncated });
  }
  current();
  return auditMigrationBatch(sourcePath, sourceHash, receipts, inspect, read, isCurrent);
}
