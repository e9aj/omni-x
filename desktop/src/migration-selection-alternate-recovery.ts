import { noteDigest } from "./migration-batch";
import { requireMissingMigrationDestinations } from "./migration-destination-preflight";
import { compareMigrationExcerptRecovery } from "./migration-excerpt-recovery";
import { compareFragmentRecovery, type FragmentRecovery } from "./migration-fragment-recovery";
import { checkedLongMessageFragment, previewLongMessageDraft, type LongMessageDraft } from "./migration-long-message";
import { verifyUnconfirmedMigrationNote, type UnconfirmedMigrationNote } from "./migration-recovery";

export type MigrationSelectionAlternateRequest = {
  kind: "excerpt" | "fragment"; note: UnconfirmedMigrationNote; existingSha256: string;
  sourcePath: string; sourceSha256: string; destination: string;
};

/** Reconstruct and create only the previously reviewed selection at an unused path. */
export async function recoverMigrationSelectionToNewDestination(options: MigrationSelectionAlternateRequest & {
  fragmentRecord?: FragmentRecovery;
  readList: (path: string, offset: number) => Promise<unknown>;
  inspect: (path: string, id: string, sha: string) => Promise<unknown>;
  readFragment: (path: string, id: string, sha: string, index: number, offset: number) => Promise<unknown>;
  read: (path: string) => Promise<unknown>;
  journal: (note: UnconfirmedMigrationNote, fragment?: LongMessageDraft) => void;
  create: (id: string, note: UnconfirmedMigrationNote, fragment?: LongMessageDraft) => Promise<unknown>;
  settle: (note: UnconfirmedMigrationNote) => void;
  isCurrent: () => boolean;
}): Promise<number> {
  const { kind, note, existingSha256, sourcePath, sourceSha256, destination, readList, inspect, readFragment, read } = options;
  const current = () => { if (!options.isCurrent()) throw new Error("The recovery review changed. Start again."); };
  if ((kind !== "excerpt" && kind !== "fragment") || note.redacted ||
      (kind === "excerpt" ? !note.excerpt || !!options.fragmentRecord : !!note.excerpt || !options.fragmentRecord) ||
      destination.normalize("NFC").toLocaleLowerCase("en-US") === note.path.normalize("NFC").toLocaleLowerCase("en-US")) {
    throw new Error("Choose a different destination for this selection.");
  }
  const fragmentRecord = options.fragmentRecord;
  if (fragmentRecord && (fragmentRecord.path !== note.path || fragmentRecord.source_sha256 !== note.source_sha256 || fragmentRecord.content_sha256 !== note.content_sha256)) {
    throw new Error("The fragment recovery binding changed.");
  }
  const position = note.excerpt?.position ?? fragmentRecord?.position;
  if (!Number.isSafeInteger(position) || position! < 0 || position! >= 10_000) throw new Error("The selection position is invalid.");
  current();
  const offset = Math.floor(position! / 200) * 200;
  const raw = await readList(sourcePath, offset);
  current();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("The original export page is unavailable.");
  const page = raw as { source_sha256?: unknown; offset?: unknown; conversations?: unknown };
  if (page.source_sha256 !== sourceSha256 || page.offset !== offset || !Array.isArray(page.conversations) || page.conversations.length > 200) throw new Error("The original export page changed.");
  const ids = page.conversations.flatMap((item: unknown) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return [];
    const id = (item as { id?: unknown }).id;
    const match = typeof id === "string" && id.length <= 220 && !/[\u0000-\u001f\u007f]/u.test(id) ? /^.+@(0|[1-9]\d{0,3})$/.exec(id) : null;
    return match && Number(match[1]) === position ? [id as string] : [];
  });
  if (ids.length !== 1) throw new Error("The original conversation could not be identified.");
  const id = ids[0];
  let fragment: LongMessageDraft | undefined;
  let expected: string;
  if (kind === "excerpt") {
    const comparison = await compareMigrationExcerptRecovery(note, existingSha256, sourcePath, sourceSha256, readList, inspect, read, options.isCurrent);
    expected = comparison.expected;
  } else {
    const comparison = await compareFragmentRecovery(fragmentRecord!, existingSha256, sourcePath, sourceSha256,
      readList, readFragment, read, options.isCurrent);
    expected = comparison.expected;
    current();
    const saved = fragmentRecord!;
    const checked = checkedLongMessageFragment(await readFragment(sourcePath, id, sourceSha256, saved.index, saved.offset), id, sourceSha256, saved.index, saved.offset);
    current();
    fragment = previewLongMessageDraft(checked, saved.start, saved.end);
    if (fragment.note !== expected) throw new Error("The reconstructed fragment changed.");
  }
  current();
  if (await noteDigest(expected) !== note.content_sha256) throw new Error("The reconstructed selection changed.");
  await requireMissingMigrationDestinations([destination], read);
  current();
  const pending: UnconfirmedMigrationNote = { path: destination, conversation_id: id, source_sha256: sourceSha256,
    content_sha256: note.content_sha256, ...(note.excerpt ? { excerpt: note.excerpt } : {}) };
  options.journal(pending, fragment);
  current();
  const result = await options.create(id, pending, fragment);
  current();
  if (!result || typeof result !== "object" || Array.isArray(result)) throw new Error("The create outcome could not be confirmed.");
  const receipt = result as Record<string, unknown>;
  const bytes = new TextEncoder().encode(expected).length;
  if (receipt.path !== destination || receipt.source_sha256 !== sourceSha256 || receipt.note_sha256 !== note.content_sha256 || receipt.size !== bytes) {
    throw new Error("The create outcome could not be confirmed.");
  }
  const readback = await read(destination);
  current();
  const size = await verifyUnconfirmedMigrationNote(pending, readback);
  current();
  options.settle(pending);
  return size;
}
