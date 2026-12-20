const sourceDigest = /^[a-f0-9]{64}$/;

export type UnconfirmedMigrationNote = {
  path: string;
  conversation_id: string;
  source_sha256: string;
  content_sha256: string;
  excerpt?: { position: number; ranges: Array<{ start: number; end: number }> };
  redacted?: true;
  redacted_position?: number;
};
export type MigrationRecoveryStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export const MIGRATION_RECOVERY_KEY = "omnix-conversation-note-recovery-v1";
const maxRecoveryNotes = 20;

function recoveryExcerpt(value: unknown): NonNullable<UnconfirmedMigrationNote["excerpt"]> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Conversation recovery metadata is unreadable.");
  const item = value as Record<string, unknown>;
  if (Object.keys(item).sort().join(",") !== "position,ranges" || !Number.isSafeInteger(item.position) ||
      (item.position as number) < 0 || (item.position as number) >= 10_000 ||
      !Array.isArray(item.ranges) || item.ranges.length < 1 || item.ranges.length > 10) {
    throw new Error("Conversation recovery metadata is unreadable.");
  }
  const ranges: Array<{ start: number; end: number }> = [];
  let total = 0;
  for (const raw of item.ranges) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw) || Object.keys(raw).sort().join(",") !== "end,start" ||
        !Number.isSafeInteger(raw.start) || !Number.isSafeInteger(raw.end) || raw.start < 0 || raw.end <= raw.start ||
        raw.end > 500_000 || (ranges.length && ranges[ranges.length - 1].end > raw.start)) {
      throw new Error("Conversation recovery metadata is unreadable.");
    }
    total += raw.end - raw.start;
    ranges.push({ start: raw.start, end: raw.end });
  }
  if (total > 8_000) throw new Error("Conversation recovery metadata is unreadable.");
  return { position: item.position as number, ranges };
}

export function migrationExcerptRecoveryMetadata(preview: {
  source: { conversation_id: string }; start: number; end: number; ranges?: Array<{ start: number; end: number }>;
}): NonNullable<UnconfirmedMigrationNote["excerpt"]> {
  const position = /^.+@(0|[1-9]\d{0,4})$/.exec(preview.source.conversation_id)?.[1];
  if (position === undefined) throw new Error("Conversation recovery metadata is invalid.");
  const ranges = preview.ranges ?? [{ start: preview.start, end: preview.end }];
  if (ranges[0]?.start !== preview.start || ranges[0]?.end !== preview.end) throw new Error("Conversation recovery metadata is invalid.");
  return recoveryExcerpt({ position: Number(position), ranges });
}

export function readMigrationRecovery(store: MigrationRecoveryStore): UnconfirmedMigrationNote[] {
  const raw = store.getItem(MIGRATION_RECOVERY_KEY);
  if (raw === null) return [];
  if (raw.length > 32_000) throw new Error("Conversation recovery metadata is unreadable.");
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Conversation recovery metadata is unreadable.");
  const record = value as Record<string, unknown>;
  if (Object.keys(record).sort().join(",") !== "notes,version" || (record.version !== 1 && record.version !== 2 && record.version !== 3 && record.version !== 4) ||
      !Array.isArray(record.notes) || record.notes.length > maxRecoveryNotes) throw new Error("Conversation recovery metadata is unreadable.");
  const notes: UnconfirmedMigrationNote[] = [];
  for (const item of record.notes) {
    if (!item || typeof item !== "object" || Array.isArray(item)) throw new Error("Conversation recovery metadata is unreadable.");
    const note = item as Record<string, unknown>;
    const hasExcerpt = record.version !== 1 && Object.hasOwn(note, "excerpt");
    const redacted = (record.version === 3 || record.version === 4) && note.redacted === true;
    const positioned = record.version === 4 && Object.hasOwn(note, "redacted_position");
    if (positioned && (!redacted || !Number.isSafeInteger(note.redacted_position) || (note.redacted_position as number) < 0 || (note.redacted_position as number) >= 10_000) ||
        hasExcerpt && redacted || Object.keys(note).sort().join(",") !== (positioned ? "content_sha256,path,redacted,redacted_position,source_sha256" : redacted ? "content_sha256,path,redacted,source_sha256" : hasExcerpt ? "content_sha256,excerpt,path,source_sha256" : "content_sha256,path,source_sha256") ||
        typeof note.path !== "string" || !note.path || note.path.length > 400 || /[\u0000-\u001f\u007f]/u.test(note.path) ||
        typeof note.source_sha256 !== "string" || !sourceDigest.test(note.source_sha256) ||
        typeof note.content_sha256 !== "string" || !sourceDigest.test(note.content_sha256) ||
        !migrationDestinationsAvailable([note.path], notes)) throw new Error("Conversation recovery metadata is unreadable.");
    notes.push({ path: note.path, conversation_id: "",
      source_sha256: note.source_sha256, content_sha256: note.content_sha256,
      ...(hasExcerpt ? { excerpt: recoveryExcerpt(note.excerpt) } : {}), ...(redacted ? { redacted: true as const } : {}),
      ...(positioned ? { redacted_position: note.redacted_position as number } : {}) });
  }
  return notes;
}

export function writeMigrationRecovery(store: MigrationRecoveryStore, notes: UnconfirmedMigrationNote[]): void {
  if (notes.length > maxRecoveryNotes) throw new Error("Too many uncertain conversation notes.");
  // Export IDs and text may be user-authored. Persist only bounded numeric
  // excerpt positions when needed to reconstruct an exact reviewed selection.
  if (notes.some((note) => note.redacted_position !== undefined && (!note.redacted || !Number.isSafeInteger(note.redacted_position) || note.redacted_position < 0 || note.redacted_position >= 10_000))) {
    throw new Error("Conversation recovery metadata is unreadable.");
  }
  const payload = JSON.stringify({ version: notes.some((note) => note.redacted_position !== undefined) ? 4 : notes.some((note) => note.redacted) ? 3 : notes.some((note) => note.excerpt) ? 2 : 1, notes: notes.map((note) => ({
    path: note.path, source_sha256: note.source_sha256, content_sha256: note.content_sha256,
    ...(note.excerpt ? { excerpt: recoveryExcerpt(note.excerpt) } : {}),
    ...(note.redacted ? { redacted: true } : {}),
    ...(note.redacted_position !== undefined ? { redacted_position: note.redacted_position } : {}),
  })) });
  readMigrationRecovery({ getItem: () => payload, setItem: () => undefined, removeItem: () => undefined });
  if (notes.length) store.setItem(MIGRATION_RECOVERY_KEY, payload);
  else store.removeItem(MIGRATION_RECOVERY_KEY);
}

export function migrationRecoveryMatches(left: UnconfirmedMigrationNote[], right: UnconfirmedMigrationNote[]): boolean {
  return left.length === right.length && left.every((note, index) =>
    note.path === right[index].path &&
    note.source_sha256 === right[index].source_sha256 && note.content_sha256 === right[index].content_sha256 && !!note.redacted === !!right[index].redacted &&
    note.redacted_position === right[index].redacted_position &&
    JSON.stringify(note.excerpt ? recoveryExcerpt(note.excerpt) : null) ===
      JSON.stringify(right[index].excerpt ? recoveryExcerpt(right[index].excerpt) : null));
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

async function migrationReadbackFingerprint(note: UnconfirmedMigrationNote, value: unknown, allowEmpty = false): Promise<{ bytes: number; matches: boolean; sha256: string }> {
  if (!note.path || !sourceDigest.test(note.source_sha256) || !sourceDigest.test(note.content_sha256) ||
      !value || typeof value !== "object" || Array.isArray(value)) throw new Error("The exact Brain note could not be verified.");
  const readback = value as Record<string, unknown>;
  if (readback.path !== note.path || typeof readback.content !== "string" || (!allowEmpty && !readback.content) || readback.content.length > 500_000) {
    throw new Error("The exact Brain note could not be verified.");
  }
  const bytes = new TextEncoder().encode(readback.content);
  if ((!allowEmpty && bytes.length < 1) || bytes.length > 5_000_000 || !globalThis.crypto?.subtle) throw new Error("The exact Brain note could not be verified.");
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  const actual = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  return { bytes: bytes.length, matches: actual === note.content_sha256, sha256: actual };
}

/** Preview a different existing note before releasing its recovery lock. Never writes the note. */
export async function reviewDifferentMigrationNote(note: UnconfirmedMigrationNote, value: unknown): Promise<{ path: string; content: string; sha256: string }> {
  const fingerprint = await migrationReadbackFingerprint(note, value, true);
  if (fingerprint.matches) throw new Error("The existing note now matches the reviewed import. Check it again.");
  return { path: note.path, content: (value as { content: string }).content, sha256: fingerprint.sha256 };
}

/** Re-read at the moment of release, so an earlier preview cannot unlock a changed note. */
export async function requireCurrentDifferentMigrationNote(note: UnconfirmedMigrationNote, reviewedSha256: string, value: unknown): Promise<void> {
  const fingerprint = await migrationReadbackFingerprint(note, value, true);
  if (!sourceDigest.test(reviewedSha256) || fingerprint.matches || fingerprint.sha256 !== reviewedSha256) {
    throw new Error("The existing note changed. Review it again before releasing the lock.");
  }
}

/** An authenticated read may settle an uncertain create without reissuing a write. */
export async function verifyUnconfirmedMigrationNote(note: UnconfirmedMigrationNote, value: unknown): Promise<number> {
  const result = await migrationReadbackFingerprint(note, value);
  if (!result.matches) throw new Error("The Brain note differs from the exact reviewed text.");
  return result.bytes;
}

export type MigrationRecoveryCheck = {
  path: string;
  state: "verified" | "absent" | "different" | "unavailable";
  bytes?: number;
};

/** Read only. The caller must recheck the durable journal before settling any result. */
export async function inspectMigrationRecoveryBatch(notes: UnconfirmedMigrationNote[],
  readNote: (path: string) => Promise<unknown>, isCurrent: () => boolean = () => true): Promise<MigrationRecoveryCheck[]> {
  if (!notes.length || notes.length > maxRecoveryNotes) throw new Error("The recovery selection is invalid.");
  // Validate the same bounded, duplicate-free metadata accepted on restart.
  writeMigrationRecovery({ getItem: () => null, setItem: () => undefined, removeItem: () => undefined }, notes);
  const results: MigrationRecoveryCheck[] = [];
  const requireCurrent = () => { if (!isCurrent()) throw new Error("Recovery check cancelled. No locks were cleared."); };
  for (const note of notes) {
    requireCurrent();
    let value: unknown;
    try { value = await readNote(note.path); }
    catch (error) {
      requireCurrent();
      const absent = error === "Brain note not found" || (error instanceof Error && error.message === "Brain note not found");
      results.push({ path: note.path, state: absent ? "absent" : "unavailable" });
      continue;
    }
    requireCurrent();
    try {
      const result = await migrationReadbackFingerprint(note, value, true);
      requireCurrent();
      results.push(result.matches ? { path: note.path, state: "verified", bytes: result.bytes } : { path: note.path, state: "different" });
    } catch {
      requireCurrent();
      results.push({ path: note.path, state: "unavailable" });
    }
  }
  requireCurrent();
  return results;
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
