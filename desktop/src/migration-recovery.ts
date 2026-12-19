const sourceDigest = /^[a-f0-9]{64}$/;

export type UnconfirmedMigrationNote = {
  path: string;
  conversation_id: string;
  source_sha256: string;
  content_sha256: string;
};
export type MigrationRecoveryStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export const MIGRATION_RECOVERY_KEY = "omnix-conversation-note-recovery-v1";
const maxRecoveryNotes = 20;

export function readMigrationRecovery(store: MigrationRecoveryStore): UnconfirmedMigrationNote[] {
  const raw = store.getItem(MIGRATION_RECOVERY_KEY);
  if (raw === null) return [];
  if (raw.length > 20_000) throw new Error("Conversation recovery metadata is unreadable.");
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Conversation recovery metadata is unreadable.");
  const record = value as Record<string, unknown>;
  if (Object.keys(record).sort().join(",") !== "notes,version" || record.version !== 1 ||
      !Array.isArray(record.notes) || record.notes.length > maxRecoveryNotes) throw new Error("Conversation recovery metadata is unreadable.");
  const notes: UnconfirmedMigrationNote[] = [];
  for (const item of record.notes) {
    if (!item || typeof item !== "object" || Array.isArray(item)) throw new Error("Conversation recovery metadata is unreadable.");
    const note = item as Record<string, unknown>;
    if (Object.keys(note).sort().join(",") !== "content_sha256,path,source_sha256" ||
        typeof note.path !== "string" || !note.path || note.path.length > 400 || /[\u0000-\u001f\u007f]/u.test(note.path) ||
        typeof note.source_sha256 !== "string" || !sourceDigest.test(note.source_sha256) ||
        typeof note.content_sha256 !== "string" || !sourceDigest.test(note.content_sha256) ||
        !migrationDestinationsAvailable([note.path], notes)) throw new Error("Conversation recovery metadata is unreadable.");
    notes.push({ path: note.path, conversation_id: "",
      source_sha256: note.source_sha256, content_sha256: note.content_sha256 });
  }
  return notes;
}

export function writeMigrationRecovery(store: MigrationRecoveryStore, notes: UnconfirmedMigrationNote[]): void {
  if (notes.length > maxRecoveryNotes) throw new Error("Too many uncertain conversation notes.");
  // Export conversation IDs can be user-authored text. Keep them in this
  // window only; restart recovery needs just the destination and digests.
  const payload = JSON.stringify({ version: 1, notes: notes.map((note) => ({
    path: note.path, source_sha256: note.source_sha256, content_sha256: note.content_sha256,
  })) });
  readMigrationRecovery({ getItem: () => payload, setItem: () => undefined, removeItem: () => undefined });
  if (notes.length) store.setItem(MIGRATION_RECOVERY_KEY, payload);
  else store.removeItem(MIGRATION_RECOVERY_KEY);
}

export function migrationRecoveryMatches(left: UnconfirmedMigrationNote[], right: UnconfirmedMigrationNote[]): boolean {
  return left.length === right.length && left.every((note, index) =>
    note.path === right[index].path &&
    note.source_sha256 === right[index].source_sha256 && note.content_sha256 === right[index].content_sha256);
}

function destinationKey(path: string): string {
  // Windows Brain paths compare without case; Unicode-equivalent spellings
  // must not bypass an uncertain create-only destination lock.
  return path.normalize("NFC").toLocaleLowerCase("en-US");
}

/** An uncertain create locks its exact destination, including after a source change. */
export function migrationDestinationsAvailable(paths: string[], uncertain: UnconfirmedMigrationNote[]): boolean {
  if (!paths.length) return false;
  const keys = paths.map(destinationKey);
  return paths.every((path) => !!path) && new Set(keys).size === keys.length &&
    keys.every((key) => !uncertain.some((note) => destinationKey(note.path) === key));
}

/** An authenticated read may settle an uncertain create without reissuing a write. */
export async function verifyUnconfirmedMigrationNote(note: UnconfirmedMigrationNote, value: unknown): Promise<number> {
  if (!note.path || !sourceDigest.test(note.source_sha256) || !sourceDigest.test(note.content_sha256) ||
      !value || typeof value !== "object" || Array.isArray(value)) throw new Error("The exact Brain note could not be verified.");
  const readback = value as Record<string, unknown>;
  if (readback.path !== note.path || typeof readback.content !== "string" || !readback.content || readback.content.length > 500_000) {
    throw new Error("The exact Brain note could not be verified.");
  }
  const bytes = new TextEncoder().encode(readback.content);
  if (bytes.length < 1 || bytes.length > 5_000_000 || !globalThis.crypto?.subtle) throw new Error("The exact Brain note could not be verified.");
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const actual = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  if (actual !== note.content_sha256) throw new Error("The Brain note differs from the exact reviewed text.");
  return bytes.length;
}

/** A failed page read suspends review actions without discarding in-window receipts. */
export function migrationReviewAllowed(sourceSha256: string, sourceVerified: boolean, receiptSha256: string): boolean {
  return sourceVerified && sourceDigest.test(sourceSha256) && receiptSha256 === sourceSha256;
}

/** Only the exact same export can recover the earlier selected review state. */
export function reconcileMigrationReinspection(previousSha256: string, returnedSha256: string, selectedId: string,
  pageIds: string[]): { retainReviews: boolean; selection: string } {
  if (!sourceDigest.test(returnedSha256) || !Array.isArray(pageIds) || pageIds.some((id) => typeof id !== "string")) {
    throw new Error("The reinspection response is invalid.");
  }
  const retainReviews = sourceDigest.test(previousSha256) && previousSha256 === returnedSha256;
  return { retainReviews, selection: retainReviews && pageIds.includes(selectedId) ? selectedId : pageIds[0] ?? "" };
}
