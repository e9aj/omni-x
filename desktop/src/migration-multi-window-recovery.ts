import { noteDigest } from "./migration-batch";
import { previewMultiWindowDraft, type MultiWindowDraft } from "./migration-multi-window";
import { checkedMessageWindow, type MessagePassage } from "./migration-message-window";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";

const key = "omnix-multi-page-migration-recovery-v1";
type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type Binding = Pick<UnconfirmedMigrationNote, "path" | "source_sha256" | "content_sha256">;
type Page = { offset: number; passages: MessagePassage[] };
type Record = Binding & { position: number; pages: Page[] };
const hash = /^[a-f0-9]{64}$/;
const invalid = () => { throw new Error("Combined recovery metadata is invalid."); };

function checked(raw: unknown): Record {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return invalid();
  const item = raw as Record;
  if (Object.keys(item).sort().join(",") !== "content_sha256,pages,path,position,source_sha256" ||
      typeof item.path !== "string" || !item.path || item.path.length > 400 || /[\u0000-\u001f\u007f]/u.test(item.path) ||
      typeof item.source_sha256 !== "string" || !hash.test(item.source_sha256) ||
      typeof item.content_sha256 !== "string" || !hash.test(item.content_sha256) ||
      !Number.isSafeInteger(item.position) || item.position < 0 || item.position >= 10_000 ||
      !Array.isArray(item.pages) || item.pages.length < 2 || item.pages.length > 3) return invalid();
  let lastOffset = -1, total = 0;
  const pages = item.pages.map((page) => {
    if (!page || typeof page !== "object" || Object.keys(page).sort().join(",") !== "offset,passages" ||
        !Number.isSafeInteger(page.offset) || page.offset <= lastOffset || page.offset > 100_000 || page.offset % 4 ||
        !Array.isArray(page.passages) || !page.passages.length || page.passages.length > 4) return invalid();
    lastOffset = page.offset;
    let lastIndex = -1;
    const passages = page.passages.map((part: MessagePassage) => {
      if (!part || Object.keys(part).sort().join(",") !== "end,index,start" ||
          !Number.isSafeInteger(part.index) || part.index <= lastIndex || part.index >= 4 ||
          !Number.isSafeInteger(part.start) || !Number.isSafeInteger(part.end) ||
          part.start < 0 || part.end <= part.start || part.end > 40_000) return invalid();
      lastIndex = part.index; total += part.end - part.start;
      return { index: part.index, start: part.start, end: part.end };
    });
    return { offset: page.offset as number, passages };
  });
  if (total > 8_000) return invalid();
  return { path: item.path, source_sha256: item.source_sha256, content_sha256: item.content_sha256,
    position: item.position, pages };
}

function same(a: Binding, b: Binding) {
  return a.path === b.path && a.source_sha256 === b.source_sha256 && a.content_sha256 === b.content_sha256;
}
function read(store: Store): Record[] {
  const raw = store.getItem(key);
  if (raw === null) return [];
  if (raw.length > 32_000) return invalid();
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || Array.isArray(value)) return invalid();
  const data = value as { version?: unknown; records?: unknown };
  if (Object.keys(data).sort().join(",") !== "records,version" || data.version !== 1 ||
      !Array.isArray(data.records) || data.records.length > 20) return invalid();
  const records = data.records.map(checked);
  if (new Set(records.map(r => r.path.normalize("NFC").toLowerCase())).size !== records.length) return invalid();
  return records;
}
function write(store: Store, records: Record[]) {
  if (!records.length) { store.removeItem(key); return; }
  const raw = JSON.stringify({ version: 1, records });
  read({ getItem: () => raw, setItem: () => undefined, removeItem: () => undefined });
  store.setItem(key, raw);
}
export function recordMultiWindowRecovery(store: Store, note: Binding, draft: MultiWindowDraft, active: Binding[]) {
  const first = draft.pages[0]?.window;
  const position = first && /^.+@(0|[1-9]\d{0,4})$/.exec(first.conversation_id)?.[1];
  if (position === undefined || !first || first.source_sha256 !== note.source_sha256 ||
      draft.pages.some(p => p.window.conversation_id !== first.conversation_id || p.window.source_sha256 !== first.source_sha256)) return invalid();
  const record = checked({ path: note.path, source_sha256: note.source_sha256, content_sha256: note.content_sha256,
    position: Number(position), pages: draft.pages.map(p => ({ offset: p.window.offset, passages: p.passages })) });
  const kept = read(store).filter(r => active.some(n => same(r, n)));
  write(store, [...kept.filter(r => r.path.normalize("NFC").toLowerCase() !== note.path.normalize("NFC").toLowerCase()), record]);
}
export function forgetMultiWindowRecovery(store: Store, note: Binding) {
  write(store, read(store).filter(r => !same(r, note)));
}
export function findMultiWindowRecovery(store: Store, note: Binding) {
  return read(store).find(r => same(r, note));
}
export function discardUnreadableMultiWindowRecovery(store: Store) {
  const raw = store.getItem(key);
  if (raw === null) return;
  try { read({ getItem: () => raw, setItem: () => undefined, removeItem: () => undefined }); }
  catch {
    if (store.getItem(key) !== raw) throw new Error("Recovery metadata changed.");
    store.removeItem(key); return;
  }
  throw new Error("Readable recovery metadata was preserved.");
}

export async function compareMultiWindowRecovery(raw: Record, existingSha256: string, path: string, sourceSha256: string,
  readList: (path: string, offset: number) => Promise<unknown>,
  readPage: (path: string, id: string, sha: string, offset: number) => Promise<unknown>,
  readNote: (path: string) => Promise<unknown>, isCurrent: () => boolean): Promise<MigrationRecoveryComparison> {
  const record = checked(raw);
  const current = () => { if (!isCurrent()) throw new Error("The comparison changed. Start again."); };
  if (!path.trim() || path.length > 400 || sourceSha256 !== record.source_sha256 ||
      !hash.test(existingSha256) || existingSha256 === record.content_sha256) throw new Error("Inspect the exact original export first.");
  current();
  const offset = Math.floor(record.position / 200) * 200;
  const rawList = await readList(path, offset);
  current();
  if (!rawList || typeof rawList !== "object") throw new Error("The original export page is unavailable.");
  const list = rawList as { source_sha256?: unknown; offset?: unknown; conversations?: unknown };
  if (list.source_sha256 !== sourceSha256 || list.offset !== offset || !Array.isArray(list.conversations) || list.conversations.length > 200)
    throw new Error("The original export page changed.");
  const matches = list.conversations.flatMap((item: unknown) => {
    const id = item && typeof item === "object" ? (item as { id?: unknown }).id : undefined;
    const position = typeof id === "string" && id.length <= 220 ? /^.+@(0|[1-9]\d{0,4})$/.exec(id)?.[1] : undefined;
    return position !== undefined && Number(position) === record.position ? [id as string] : [];
  });
  if (matches.length !== 1) throw new Error("The original conversation could not be identified.");
  const selections = [];
  for (const part of record.pages) {
    current();
    const rawPage = await readPage(path, matches[0], sourceSha256, part.offset);
    current();
    selections.push({ window: checkedMessageWindow(rawPage, matches[0], sourceSha256, part.offset), passages: part.passages });
  }
  const draft = previewMultiWindowDraft(selections);
  if (await noteDigest(draft.note) !== record.content_sha256) throw new Error("The reconstructed draft differs from the reviewed note.");
  current();
  const rawNote = await readNote(record.path);
  current();
  if (!rawNote || typeof rawNote !== "object" || Array.isArray(rawNote)) throw new Error("The existing note is unavailable.");
  const note = rawNote as { path?: unknown; content?: unknown };
  if (note.path !== record.path || typeof note.content !== "string" || note.content.length > 500_000 ||
      await noteDigest(note.content) !== existingSha256) throw new Error("The existing note changed. Review it again.");
  current();
  return { expected: draft.note, existing: note.content, existingSha256 };
}
