import { noteDigest } from "./migration-batch";
import { checkedLongMessageFragment, previewLongMessageDraft, type LongMessageDraft } from "./migration-long-message";
import type { UnconfirmedMigrationNote } from "./migration-recovery";
import type { MigrationRecoveryComparison } from "./migration-recovery-comparison";

const key = "omnix-fragment-migration-recovery-v1";
type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type Binding = Pick<UnconfirmedMigrationNote, "path" | "source_sha256" | "content_sha256">;
export type FragmentRecovery = Binding & { position: number; index: number; offset: number; start: number; end: number };
const hash = /^[a-f0-9]{64}$/;
const invalid = (): never => { throw new Error("Long-message recovery metadata is invalid."); };

function checked(raw: unknown): FragmentRecovery {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return invalid();
  const r = raw as FragmentRecovery;
  const integer = (n: unknown, min: number, max: number) => Number.isSafeInteger(n) && (n as number) >= min && (n as number) <= max;
  if (Object.keys(r).sort().join(",") !== "content_sha256,end,index,offset,path,position,source_sha256,start" ||
      typeof r.path !== "string" || !r.path || r.path.length > 400 || /[\u0000-\u001f\u007f]/u.test(r.path) ||
      typeof r.source_sha256 !== "string" || !hash.test(r.source_sha256) || typeof r.content_sha256 !== "string" || !hash.test(r.content_sha256) ||
      !integer(r.position, 0, 9999) || !integer(r.index, 0, 99999) || !integer(r.offset, 0, 25_000_000) || r.offset % 8000 ||
      !integer(r.start, 0, 15999) || !integer(r.end, 1, 16000) || r.end <= r.start || r.end - r.start > 8000) return invalid();
  return { path: r.path, source_sha256: r.source_sha256, content_sha256: r.content_sha256,
    position: r.position, index: r.index, offset: r.offset, start: r.start, end: r.end };
}
function same(a: Binding, b: Binding) {
  return a.path === b.path && a.source_sha256 === b.source_sha256 && a.content_sha256 === b.content_sha256;
}
function read(store: Store): FragmentRecovery[] {
  const raw = store.getItem(key);
  if (raw === null) return [];
  if (raw.length > 32_000) return invalid();
  const data: unknown = JSON.parse(raw);
  if (!data || typeof data !== "object" || Array.isArray(data)) return invalid();
  const value = data as { version?: unknown; records?: unknown };
  if (Object.keys(value).sort().join(",") !== "records,version" || value.version !== 1 ||
      !Array.isArray(value.records) || value.records.length > 20) return invalid();
  const records = value.records.map(checked);
  if (new Set(records.map(r => r.path.normalize("NFC").toLowerCase())).size !== records.length) return invalid();
  return records;
}
function write(store: Store, records: FragmentRecovery[]) {
  if (!records.length) { store.removeItem(key); return; }
  const raw = JSON.stringify({ version: 1, records });
  read({ getItem: () => raw, setItem: () => undefined, removeItem: () => undefined });
  store.setItem(key, raw);
}
/** Store only positions and digests. The ordinary recovery journal remains authoritative. */
export function recordFragmentRecovery(store: Store, note: Binding, draft: LongMessageDraft, active: Binding[]) {
  const position = /^.+@(0|[1-9]\d{0,3})$/.exec(draft.fragment.conversation_id)?.[1];
  if (position === undefined || draft.fragment.source_sha256 !== note.source_sha256) return invalid();
  const record = checked({ path: note.path, source_sha256: note.source_sha256, content_sha256: note.content_sha256,
    position: Number(position), index: draft.fragment.index, offset: draft.fragment.offset,
    start: draft.start, end: draft.end });
  const kept = read(store).filter(r => active.some(n => same(r, n)) && r.path.normalize("NFC").toLowerCase() !== note.path.normalize("NFC").toLowerCase());
  write(store, [...kept, record]);
}
export function forgetFragmentRecovery(store: Store, note: Binding) { write(store, read(store).filter(r => !same(r, note))); }
export function findFragmentRecovery(store: Store, note: Binding) { return read(store).find(r => same(r, note)); }
export function discardUnreadableFragmentRecovery(store: Store) {
  const raw = store.getItem(key);
  if (raw === null) return;
  try { read({ getItem: () => raw, setItem: () => undefined, removeItem: () => undefined }); }
  catch {
    if (store.getItem(key) !== raw) throw new Error("Recovery metadata changed.");
    store.removeItem(key); return;
  }
  throw new Error("Readable recovery metadata was preserved.");
}

/** Rebuild the exact original selection and read the current note without writing either. */
export async function compareFragmentRecovery(record: FragmentRecovery, existingSha: string, path: string, source: string,
  readList: (path: string, offset: number) => Promise<unknown>,
  readFragment: (path: string, id: string, sha: string, index: number, offset: number) => Promise<unknown>,
  readNote: (path: string) => Promise<unknown>, isCurrent: () => boolean): Promise<MigrationRecoveryComparison> {
  const saved = checked(record);
  const current = () => { if (!isCurrent()) throw new Error("The comparison changed. Start again."); };
  if (!path.trim() || path.length > 400 || source !== saved.source_sha256 || !hash.test(existingSha) || existingSha === saved.content_sha256) {
    throw new Error("Inspect the exact original export first.");
  }
  current();
  const offset = Math.floor(saved.position / 200) * 200;
  const raw = await readList(path, offset); current();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return invalid();
  const page = raw as { source_sha256?: unknown; offset?: unknown; conversations?: unknown };
  if (page.source_sha256 !== source || page.offset !== offset || !Array.isArray(page.conversations) || page.conversations.length > 200) return invalid();
  const ids = page.conversations.flatMap((item: unknown) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return [];
    const id = (item as { id?: unknown }).id;
    const match = typeof id === "string" && id.length <= 220 && !/[\u0000-\u001f\u007f]/u.test(id) ? /^.+@(0|[1-9]\d{0,3})$/.exec(id) : null;
    return match && Number(match[1]) === saved.position ? [id as string] : [];
  });
  if (ids.length !== 1) return invalid();
  const fragment = checkedLongMessageFragment(await readFragment(path, ids[0], source, saved.index, saved.offset), ids[0], source, saved.index, saved.offset);
  current();
  const draft = previewLongMessageDraft(fragment, saved.start, saved.end);
  if (await noteDigest(draft.note) !== saved.content_sha256) throw new Error("The reconstructed passage differs from the reviewed note.");
  current();
  const value = await readNote(saved.path); current();
  if (!value || typeof value !== "object" || Array.isArray(value)) return invalid();
  const note = value as { path?: unknown; content?: unknown };
  if (note.path !== saved.path || typeof note.content !== "string" || note.content.length > 500_000 ||
      await noteDigest(note.content) !== existingSha) throw new Error("The existing note changed. Review it again.");
  current();
  return { expected: draft.note, existing: note.content, existingSha256: existingSha };
}
