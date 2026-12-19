import { noteDigest } from "./migration-batch";
import { previewMigrationExcerptRanges } from "./migration-excerpt";
import { migrationExcerptRecoveryMetadata, type UnconfirmedMigrationNote } from "./migration-recovery";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";

/** Reconstruct a previously reviewed excerpt without storing source text or issuing a write. */
export async function compareMigrationExcerptRecovery(note: UnconfirmedMigrationNote, existingSha256: string,
  path: string, source: string, readPage: (path: string, offset: number) => Promise<unknown>,
  inspect: (path: string, id: string, source: string) => Promise<unknown>,
  readNote: (path: string) => Promise<unknown>, isCurrent: () => boolean = () => true): Promise<MigrationRecoveryComparison> {
  const current = () => { if (!isCurrent()) throw new Error("The comparison changed. Start again."); };
  const digest = /^[a-f0-9]{64}$/;
  const excerpt = note.excerpt;
  if (!excerpt || !Number.isSafeInteger(excerpt.position) || excerpt.position < 0 || excerpt.position >= 10_000 ||
      !path.trim() || path.length > 400 || !digest.test(source) || source !== note.source_sha256 ||
      !digest.test(note.content_sha256) || !digest.test(existingSha256) || !note.path) {
    throw new Error("Inspect the exact original export before comparing this excerpt.");
  }
  current();
  const offset = Math.floor(excerpt.position / 200) * 200;
  const rawPage = await readPage(path, offset);
  current();
  if (!rawPage || typeof rawPage !== "object" || Array.isArray(rawPage)) throw new Error("The original export page is unavailable.");
  const page = rawPage as { source_sha256?: unknown; offset?: unknown; conversations?: unknown };
  if (page.source_sha256 !== source || page.offset !== offset || !Array.isArray(page.conversations) || page.conversations.length > 200) {
    throw new Error("The original export page changed. Inspect it again.");
  }
  const ids = page.conversations.flatMap((item: unknown) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return [];
    const id = (item as { id?: unknown }).id;
    const match = typeof id === "string" && id.length <= 220 && !/[\u0000-\u001f\u007f]/u.test(id) ? /^.+@(0|[1-9]\d{0,4})$/.exec(id) : null;
    return match && Number(match[1]) === excerpt.position ? [id as string] : [];
  });
  if (ids.length !== 1) throw new Error("The original conversation position could not be verified.");
  const raw = await inspect(path, ids[0], source);
  current();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("The original conversation is unavailable.");
  const inspected = raw as Record<string, unknown>;
  if (inspected.conversation_id !== ids[0] || inspected.source_sha256 !== source ||
      typeof inspected.content !== "string" || inspected.content.length > 500_000) throw new Error("The original conversation changed.");
  const preview = previewMigrationExcerptRanges({ conversation_id: ids[0], source_sha256: source,
    content: inspected.content.replace(/\r\n?/g, "\n") }, excerpt.ranges);
  const metadata = migrationExcerptRecoveryMetadata(preview);
  if (JSON.stringify(metadata) !== JSON.stringify(excerpt) || await noteDigest(preview.note) !== note.content_sha256) {
    throw new Error("The reconstructed excerpt differs from the exact reviewed note.");
  }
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
