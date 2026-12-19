import { noteDigest } from "./migration-batch";
import type { UnconfirmedMigrationNote } from "./migration-recovery";

const digest = /^[a-f0-9]{64}$/;
export type MigrationRecoveryComparison = { expected: string; existing: string; existingSha256: string };

/** Read and verify both sides without changing a note or releasing a lock. */
export async function compareMigrationRecovery(note: UnconfirmedMigrationNote, existingSha256: string,
  sourcePath: string, sourceSha256: string, conversationId: string,
  inspectSource: (path: string, id: string, sha256: string) => Promise<unknown>,
  readNote: (path: string) => Promise<unknown>, isCurrent: () => boolean = () => true): Promise<MigrationRecoveryComparison> {
  const requireCurrent = () => { if (!isCurrent()) throw new Error("The comparison changed. Start again."); };
  if (!digest.test(note.source_sha256) || !digest.test(note.content_sha256) || !digest.test(existingSha256) ||
      sourceSha256 !== note.source_sha256 || !sourcePath.trim() || sourcePath.length > 400 ||
      !/^.+@(0|[1-9]\d{0,4})$/.test(conversationId) || !note.path) {
    throw new Error("Select the original export and conversation for this recovery entry.");
  }
  requireCurrent();
  const source = await inspectSource(sourcePath, conversationId, sourceSha256);
  requireCurrent();
  if (!source || typeof source !== "object" || Array.isArray(source)) throw new Error("The source could not be verified.");
  const inspected = source as Record<string, unknown>;
  if (inspected.conversation_id !== conversationId || inspected.source_sha256 !== sourceSha256 ||
      typeof inspected.content !== "string" || !inspected.content || inspected.content.length > 500_000 ||
      await noteDigest(inspected.content) !== note.content_sha256) {
    throw new Error("This conversation does not match the original reviewed import. Select the original conversation and export path.");
  }
  requireCurrent();
  const value = await readNote(note.path);
  requireCurrent();
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("The existing note could not be verified.");
  const existing = value as Record<string, unknown>;
  if (existing.path !== note.path || typeof existing.content !== "string" || existing.content.length > 500_000 ||
      await noteDigest(existing.content) !== existingSha256 || existingSha256 === note.content_sha256) {
    throw new Error("The existing note changed. Review it again before comparing.");
  }
  requireCurrent();
  return { expected: inspected.content, existing: existing.content, existingSha256 };
}
