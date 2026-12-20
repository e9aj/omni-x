import { noteDigest } from "./migration-batch";
import { validateMigrationDestinations } from "./migration-destination-preflight";

export type MigrationBatchReceipt = {
  path: string;
  conversation_id: string;
  source_sha256: string;
  content_sha256: string;
  message_count: number;
  import_truncated: boolean;
};
export type MigrationBatchAudit = {
  path: string;
  state: "exact" | "different" | "missing" | "source_unverified" | "note_unavailable";
};

function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

/** Read-only verification of a successfully imported batch against its reviewed source. */
export async function auditMigrationBatch(
  sourcePath: string, sourceHash: string, receipts: MigrationBatchReceipt[],
  inspect: (path: string, id: string, sha256: string) => Promise<unknown>,
  read: (path: string) => Promise<unknown>,
  isCurrent: () => boolean = () => true,
): Promise<MigrationBatchAudit[]> {
  const digest = /^[a-f0-9]{64}$/;
  const current = () => { if (!isCurrent()) throw new Error("The batch audit changed. Start again."); };
  if (!sourcePath || sourcePath !== sourcePath.trim() || sourcePath.length > 400 ||
      /[\u0000-\u001f\u007f]/u.test(sourcePath) || !digest.test(sourceHash) ||
      !receipts.length || receipts.length > 10 ||
      new Set(receipts.map((item) => item.conversation_id)).size !== receipts.length ||
      receipts.some((item) => item.source_sha256 !== sourceHash || !digest.test(item.content_sha256) ||
        !/^.+@(0|[1-9]\d{0,3})$/.test(item.conversation_id) ||
        !Number.isInteger(item.message_count) || item.message_count < 1 || item.message_count > 100 ||
        typeof item.import_truncated !== "boolean")) {
    throw new Error("The saved batch receipt is invalid.");
  }
  validateMigrationDestinations(receipts.map((item) => item.path));
  const results: MigrationBatchAudit[] = [];
  for (const receipt of receipts) {
    current();
    let source: unknown;
    try { source = await inspect(sourcePath, receipt.conversation_id, sourceHash); }
    catch { current(); results.push({ path: receipt.path, state: "source_unverified" }); continue; }
    current();
    if (!record(source) || source.conversation_id !== receipt.conversation_id ||
        source.source_sha256 !== sourceHash || source.message_count !== receipt.message_count ||
        source.import_truncated !== receipt.import_truncated || typeof source.content !== "string" ||
        !source.content || source.content.length > 500_000 ||
        await noteDigest(source.content) !== receipt.content_sha256) {
      current(); results.push({ path: receipt.path, state: "source_unverified" }); continue;
    }
    current();
    let note: unknown;
    try { note = await read(receipt.path); }
    catch (error) {
      current();
      const missing = error === "Brain note not found" || (error instanceof Error && error.message === "Brain note not found");
      results.push({ path: receipt.path, state: missing ? "missing" : "note_unavailable" }); continue;
    }
    current();
    if (!record(note) || note.path !== receipt.path || typeof note.content !== "string" ||
        !note.content || note.content.length > 500_000) {
      results.push({ path: receipt.path, state: "note_unavailable" }); continue;
    }
    const hash = await noteDigest(note.content);
    current();
    results.push({ path: receipt.path, state: hash === receipt.content_sha256 ? "exact" : "different" });
  }
  current();
  return results;
}
