import { noteDigest } from "./migration-batch";
import { previewRedactedMigrationDraft } from "./migration-redacted-draft";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";
import type { UnconfirmedMigrationNote } from "./migration-recovery";

/** Resolve a saved position in one metadata page of the exact local export. */
export async function locateRedactedMigrationConversation(note: UnconfirmedMigrationNote, path: string, source: string,
  readPage: (path: string, offset: number) => Promise<unknown>, isCurrent: () => boolean = () => true): Promise<string> {
  const position = note.redacted_position;
  const current = () => { if (!isCurrent()) throw new Error("The recovery lookup changed. Start again."); };
  if (!note.redacted || !Number.isSafeInteger(position) || position === undefined || position < 0 || position >= 10_000 ||
      !/^[a-f0-9]{64}$/.test(source) || source !== note.source_sha256 || !path.trim() || path.length > 400) {
    throw new Error("Inspect the exact original export before locating its conversation.");
  }
  current();
  const raw = await readPage(path, Math.floor(position / 200) * 200);
  current();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("The original export page is unavailable.");
  const page = raw as Record<string, unknown>;
  if (page.source_sha256 !== source || page.offset !== Math.floor(position / 200) * 200 ||
      !Array.isArray(page.conversations) || page.conversations.length > 200) throw new Error("The original export page changed. Inspect it again.");
  const matches = page.conversations.flatMap((item: unknown) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return [];
    const id = (item as { id?: unknown }).id;
    if (typeof id !== "string" || id.length > 220 || /[\u0000-\u001f\u007f]/u.test(id)) return [];
    const match = /^.+@(0|[1-9]\d{0,4})$/.exec(id);
    return match && Number(match[1]) === position ? [id] : [];
  });
  if (matches.length !== 1) throw new Error("The saved conversation position could not be verified.");
  return matches[0];
}

/** Reconstruct a redacted import using phrases supplied only for this review. */
export async function compareRedactedMigrationRecovery(note: UnconfirmedMigrationNote, existingSha256: string,
  sourcePath: string, sourceSha256: string, conversationId: string, phrases: string[],
  inspect: (path: string, id: string, sha256: string) => Promise<unknown>, readNote: (path: string) => Promise<unknown>,
  isCurrent: () => boolean = () => true): Promise<MigrationRecoveryComparison> {
  const digest = /^[a-f0-9]{64}$/;
  const current = () => { if (!isCurrent()) throw new Error("The comparison changed. Start again."); };
  if (!note.redacted || note.excerpt || !note.path || !digest.test(note.content_sha256) || !digest.test(existingSha256) ||
      !digest.test(sourceSha256) || sourceSha256 !== note.source_sha256 || !sourcePath.trim() || sourcePath.length > 400 ||
      !/^.+@(0|[1-9]\d{0,4})$/.test(conversationId) ||
      (note.redacted_position !== undefined && Number(conversationId.split("@").at(-1)) !== note.redacted_position)) throw new Error("Select the exact original export and conversation.");
  current();
  const raw = await inspect(sourcePath, conversationId, sourceSha256);
  current();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("The original conversation could not be verified.");
  const source = raw as Record<string, unknown>;
  if (source.conversation_id !== conversationId || source.source_sha256 !== sourceSha256 || typeof source.content !== "string" ||
      source.content.length > 500_000) throw new Error("The original conversation could not be verified.");
  const preview = previewRedactedMigrationDraft({ conversation_id: conversationId, source_sha256: sourceSha256,
    content: source.content.replace(/\r\n?/g, "\n") }, phrases);
  if (await noteDigest(preview.note) !== note.content_sha256) throw new Error("The reconstructed redacted note differs from the exact reviewed import.");
  current();
  const saved = await readNote(note.path);
  current();
  if (!saved || typeof saved !== "object" || Array.isArray(saved)) throw new Error("The existing note could not be verified.");
  const existing = saved as Record<string, unknown>;
  if (existing.path !== note.path || typeof existing.content !== "string" || existing.content.length > 500_000 ||
      await noteDigest(existing.content) !== existingSha256 || existingSha256 === note.content_sha256) {
    throw new Error("The existing note changed. Review it again before comparing.");
  }
  current();
  return { expected: preview.note, existing: existing.content, existingSha256 };
}
