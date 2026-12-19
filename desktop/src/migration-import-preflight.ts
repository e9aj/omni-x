import { noteDigest, reviewedMigrationImports, type MigrationBatchItem, type MigrationBatchPlan, type MigrationReviewReceipt } from "./migration-batch";
import { validateMigrationDestinations } from "./migration-destination-preflight";

export type MigrationPreflightTarget = {
  conversation_id: string; destination: string; reviewed_sha256: string; message_count: number; import_truncated: boolean;
};
export type MigrationDestinationResult = { destination: string; state: "missing" | "exists" | "unknown" };
const digest = /^[a-f0-9]{64}$/;

/** Construct the same create-only plan used by the importer, or expose no usable plan. */
export function migrationPreflightTargets(planned: MigrationBatchPlan[], selected: MigrationBatchItem[],
  receipts: MigrationReviewReceipt[], source: string): MigrationPreflightTarget[] {
  try {
    const imports = reviewedMigrationImports(planned, selected, receipts, source);
    validateMigrationDestinations(imports.map((item) => item.destination));
    return imports.map((item) => {
      const receipt = receipts.find((entry) => entry.conversation_id === item.conversation_id)!;
      return { ...item, message_count: receipt.message_count, import_truncated: receipt.import_truncated };
    });
  } catch { return []; }
}

/** Read only the selected source notes and destinations. No create is authorised here. */
export async function checkMigrationImport(path: string, source: string, targets: MigrationPreflightTarget[],
  inspect: (path: string, id: string, source: string) => Promise<unknown>,
  read: (destination: string) => Promise<unknown>, isCurrent: () => boolean = () => true): Promise<MigrationDestinationResult[]> {
  const current = () => { if (!isCurrent()) throw new Error("The import selection changed. Check it again."); };
  if (!path.trim() || path !== path.trim() || path.length > 400 || /[\u0000-\u001f\u007f]/u.test(path) ||
      !digest.test(source) || !targets.length || targets.length > 10 ||
      new Set(targets.map((item) => item.conversation_id)).size !== targets.length ||
      targets.some((item) => item.conversation_id.length > 220 || !/^.+@(0|[1-9]\d{0,4})$/.test(item.conversation_id) || !digest.test(item.reviewed_sha256) ||
        !Number.isInteger(item.message_count) || item.message_count < 1 || item.message_count > 100 ||
        typeof item.import_truncated !== "boolean")) throw new Error("The reviewed import plan is invalid.");
  validateMigrationDestinations(targets.map((item) => item.destination));
  for (const target of targets) {
    current();
    const value = await inspect(path, target.conversation_id, source);
    current();
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("The selected source could not be verified.");
    const note = value as Record<string, unknown>;
    if (note.conversation_id !== target.conversation_id || note.source_sha256 !== source ||
        note.message_count !== target.message_count || note.import_truncated !== target.import_truncated ||
        typeof note.content !== "string" || !note.content || note.content.length > 500_000 ||
        await noteDigest(note.content) !== target.reviewed_sha256) {
      throw new Error("The source no longer matches the exact reviewed note. Reinspect the export.");
    }
  }
  const results: MigrationDestinationResult[] = [];
  for (const target of targets) {
    current();
    let state: MigrationDestinationResult["state"];
    try { await read(target.destination); state = "exists"; }
    catch (error) {
      state = error === "Brain note not found" || (error instanceof Error && error.message === "Brain note not found") ? "missing" : "unknown";
    }
    current();
    results.push({ destination: target.destination, state });
  }
  return results;
}
