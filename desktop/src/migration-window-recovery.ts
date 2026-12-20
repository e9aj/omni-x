import { noteDigest } from "./migration-batch";
import { checkedMessageWindow, previewWindowDraft, type MessagePassage, type WindowDraft } from "./migration-message-window";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";

export const WINDOW_RECOVERY_KEY = "omnix-paged-migration-recovery-v1";
type StorageAccess = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type Binding = Pick<UnconfirmedMigrationNote, "path" | "source_sha256" | "content_sha256">;
export type WindowRecoveryRecord = Binding & { position: number; offset: number; passages: MessagePassage[] };
const digest = /^[a-f0-9]{64}$/;

function checkedRecord(raw: unknown): WindowRecoveryRecord {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Paged recovery metadata is invalid.");
  const item = raw as WindowRecoveryRecord;
  if (Object.keys(item).sort().join(",") !== "content_sha256,offset,passages,path,position,source_sha256" ||
      typeof item.path !== "string" || !item.path || item.path.length > 400 || /[\u0000-\u001f\u007f]/u.test(item.path) ||
      typeof item.source_sha256 !== "string" || !digest.test(item.source_sha256) ||
      typeof item.content_sha256 !== "string" || !digest.test(item.content_sha256) ||
      !Number.isSafeInteger(item.position) || item.position < 0 || item.position >= 10_000 ||
      !Number.isSafeInteger(item.offset) || item.offset < 0 || item.offset > 100_000 || item.offset % 4 ||
      !Array.isArray(item.passages) || !item.passages.length || item.passages.length > 4) {
    throw new Error("Paged recovery metadata is invalid.");
  }
  let total = 0, previous = -1;
  const passages = item.passages.map((part) => {
    if (!part || Object.keys(part).sort().join(",") !== "end,index,start" ||
        !Number.isSafeInteger(part.index) || part.index <= previous || part.index >= 4 ||
        !Number.isSafeInteger(part.start) || !Number.isSafeInteger(part.end) ||
        part.start < 0 || part.end <= part.start || part.end > 40_000) throw new Error("Paged recovery metadata is invalid.");
    previous = part.index; total += part.end - part.start;
    return { index: part.index, start: part.start, end: part.end };
  });
  if (total > 8_000) throw new Error("Paged recovery metadata is invalid.");
  return { path: item.path, source_sha256: item.source_sha256, content_sha256: item.content_sha256,
    position: item.position, offset: item.offset, passages };
}

function sameBinding(a: Binding, b: Binding): boolean {
  return a.path === b.path && a.source_sha256 === b.source_sha256 && a.content_sha256 === b.content_sha256;
}

export function readWindowRecovery(storage: StorageAccess): WindowRecoveryRecord[] {
  const raw = storage.getItem(WINDOW_RECOVERY_KEY);
  if (raw === null) return [];
  if (raw.length > 32_000) throw new Error("Paged recovery metadata is invalid.");
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Paged recovery metadata is invalid.");
  const data = value as { version?: unknown; records?: unknown };
  if (Object.keys(data).sort().join(",") !== "records,version" || data.version !== 1 ||
      !Array.isArray(data.records) || data.records.length > 20) throw new Error("Paged recovery metadata is invalid.");
  const records = data.records.map(checkedRecord);
  if (new Set(records.map((record) => record.path.normalize("NFC").toLowerCase())).size !== records.length) {
    throw new Error("Paged recovery metadata is invalid.");
  }
  return records;
}

function writeRecords(storage: StorageAccess, records: WindowRecoveryRecord[]) {
  if (!records.length) { storage.removeItem(WINDOW_RECOVERY_KEY); return; }
  const raw = JSON.stringify({ version: 1, records: records.map(checkedRecord) });
  readWindowRecovery({ getItem: () => raw, setItem: () => undefined, removeItem: () => undefined });
  storage.setItem(WINDOW_RECOVERY_KEY, raw);
}

/** Only numeric selection metadata is stored. The ordinary journal remains authoritative. */
export function recordWindowRecovery(storage: StorageAccess, note: Binding, draft: WindowDraft, active: Binding[]) {
  const position = /^.+@(0|[1-9]\d{0,4})$/.exec(draft.window.conversation_id)?.[1];
  if (position === undefined || draft.window.source_sha256 !== note.source_sha256) throw new Error("Paged recovery metadata is invalid.");
  const record = checkedRecord({ path: note.path, source_sha256: note.source_sha256, content_sha256: note.content_sha256,
    position: Number(position), offset: draft.window.offset, passages: draft.passages });
  const kept = readWindowRecovery(storage).filter((item) => active.some((entry) => sameBinding(item, entry)));
  writeRecords(storage, [...kept.filter((item) => item.path.normalize("NFC").toLowerCase() !== note.path.normalize("NFC").toLowerCase()), record]);
}

export function forgetWindowRecovery(storage: StorageAccess, note: Binding) {
  writeRecords(storage, readWindowRecovery(storage).filter((item) => !sameBinding(item, note)));
}

export function findWindowRecovery(storage: StorageAccess, note: Binding): WindowRecoveryRecord | undefined {
  return readWindowRecovery(storage).find((item) => sameBinding(item, note));
}

/** Explicit recovery of corrupt optional metadata never removes a readable record. */
export function discardUnreadableWindowRecovery(storage: StorageAccess) {
  const raw = storage.getItem(WINDOW_RECOVERY_KEY);
  if (raw === null) return;
  try {
    readWindowRecovery({ getItem: () => raw, setItem: () => undefined, removeItem: () => undefined });
  } catch {
    if (storage.getItem(WINDOW_RECOVERY_KEY) !== raw) throw new Error("Paged recovery metadata changed.");
    storage.removeItem(WINDOW_RECOVERY_KEY); return;
  }
  throw new Error("Paged recovery metadata is readable and was preserved.");
}

/** Reconstruct and verify both sides. This performs reads only. */
export async function compareWindowRecovery(record: WindowRecoveryRecord, existingSha256: string, path: string,
  sourceSha256: string, readList: (path: string, offset: number) => Promise<unknown>,
  readWindow: (path: string, id: string, sha: string, offset: number) => Promise<unknown>,
  readNote: (path: string) => Promise<unknown>, isCurrent: () => boolean): Promise<MigrationRecoveryComparison> {
  const saved = checkedRecord(record);
  const current = () => { if (!isCurrent()) throw new Error("The comparison changed. Start again."); };
  if (!path.trim() || path.length > 400 || sourceSha256 !== saved.source_sha256 ||
      !digest.test(existingSha256) || existingSha256 === saved.content_sha256) throw new Error("Inspect the exact original export first.");
  current();
  const offset = Math.floor(saved.position / 200) * 200;
  const rawList = await readList(path, offset);
  current();
  if (!rawList || typeof rawList !== "object") throw new Error("The original export page is unavailable.");
  const list = rawList as { source_sha256?: unknown; offset?: unknown; conversations?: unknown };
  if (list.source_sha256 !== sourceSha256 || list.offset !== offset || !Array.isArray(list.conversations) || list.conversations.length > 200) {
    throw new Error("The original export page changed.");
  }
  const matches = list.conversations.flatMap((item: unknown) => {
    if (!item || typeof item !== "object") return [];
    const id = (item as { id?: unknown }).id;
    const position = typeof id === "string" && id.length <= 220 ? /^.+@(0|[1-9]\d{0,4})$/.exec(id)?.[1] : undefined;
    return position !== undefined && Number(position) === saved.position ? [id as string] : [];
  });
  if (matches.length !== 1) throw new Error("The original conversation could not be identified.");
  const rawPage = await readWindow(path, matches[0], sourceSha256, saved.offset);
  current();
  const page = checkedMessageWindow(rawPage, matches[0], sourceSha256, saved.offset);
  const draft = previewWindowDraft(page, saved.passages);
  if (await noteDigest(draft.note) !== saved.content_sha256) throw new Error("The reconstructed draft differs from the reviewed note.");
  current();
  const rawNote = await readNote(saved.path);
  current();
  if (!rawNote || typeof rawNote !== "object" || Array.isArray(rawNote)) throw new Error("The existing note is unavailable.");
  const note = rawNote as { path?: unknown; content?: unknown };
  if (note.path !== saved.path || typeof note.content !== "string" || note.content.length > 500_000 ||
      await noteDigest(note.content) !== existingSha256) throw new Error("The existing note changed. Review it again.");
  current();
  return { expected: draft.note, existing: note.content, existingSha256 };
}
