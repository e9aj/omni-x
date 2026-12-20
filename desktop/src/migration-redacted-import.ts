import { noteDigest } from "./migration-batch";
import { reviewedRedactedMigrationDraft, type RedactedMigrationDraft } from "./migration-redacted-draft";

/** Reinspect the exact source before a separately authorised create-only write. */
export async function verifyRedactedMigrationImport(preview: RedactedMigrationDraft,
  inspect: (id: string, sha256: string) => Promise<unknown>, isCurrent: () => boolean): Promise<{ note: string; sha256: string }> {
  const requireCurrent = () => { if (!isCurrent()) throw new Error("The migration review changed. Review the redactions again."); };
  requireCurrent();
  const checked = reviewedRedactedMigrationDraft(preview, preview.source, preview.phrases);
  const raw = await inspect(checked.source.conversation_id, checked.source.source_sha256);
  requireCurrent();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("The original conversation could not be verified.");
  const fresh = raw as Record<string, unknown>;
  if (fresh.conversation_id !== checked.source.conversation_id || fresh.source_sha256 !== checked.source.source_sha256 ||
      typeof fresh.content !== "string" || fresh.content.replace(/\r\n?/g, "\n") !== checked.source.content) throw new Error("The source changed. Review the redactions again.");
  const sha256 = await noteDigest(checked.note);
  requireCurrent();
  return { note: checked.note, sha256 };
}
