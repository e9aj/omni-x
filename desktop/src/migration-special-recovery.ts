import type { UnconfirmedMigrationNote } from "./migration-recovery";

const KEY = "omnix-special-migration-recovery-v1";
const HASH = /^[a-f0-9]{64}$/;
type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type Binding = Pick<UnconfirmedMigrationNote, "path" | "source_sha256" | "content_sha256">;
export type SpecialRecovery = Binding & { position: number } & ({ kind: "part"; part: number } | { kind: "branch"; branch_id: string });
const invalid = (): never => { throw new Error("Special migration recovery metadata is invalid."); };
function checked(raw: unknown): SpecialRecovery {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return invalid();
  const r = raw as SpecialRecovery;
  const keys = r.kind === "part" ? "content_sha256,kind,part,path,position,source_sha256" : "branch_id,content_sha256,kind,path,position,source_sha256";
  if (Object.keys(r).sort().join(",") !== keys || !["part", "branch"].includes(r.kind) ||
      typeof r.path !== "string" || !r.path || r.path.length > 400 || /[\u0000-\u001f\u007f]/u.test(r.path) ||
      typeof r.source_sha256 !== "string" || !HASH.test(r.source_sha256) || typeof r.content_sha256 !== "string" || !HASH.test(r.content_sha256) ||
      !Number.isSafeInteger(r.position) || r.position < 0 || r.position >= 10000 ||
      (r.kind === "part" ? !Number.isSafeInteger(r.part) || r.part < 0 || r.part >= 40 : typeof r.branch_id !== "string" || !HASH.test(r.branch_id))) return invalid();
  return r;
}
function same(a: Binding, b: Binding) {
  return a.path === b.path && a.source_sha256 === b.source_sha256 && a.content_sha256 === b.content_sha256;
}
function read(store: Store): SpecialRecovery[] {
  const text = store.getItem(KEY);
  if (text === null) return [];
  if (text.length > 32000) return invalid();
  const value = JSON.parse(text) as { version: number; records: unknown[] };
  if (!value || Object.keys(value).sort().join(",") !== "records,version" || value.version !== 1 ||
      !Array.isArray(value.records) || value.records.length > 20) return invalid();
  const records = value.records.map(checked);
  if (new Set(records.map(r => r.path.normalize("NFC").toLowerCase())).size !== records.length) return invalid();
  return records;
}
function write(store: Store, records: SpecialRecovery[]) {
  if (!records.length) { store.removeItem(KEY); return; }
  const text = JSON.stringify({ version: 1, records });
  read({ getItem: () => text, setItem: () => undefined, removeItem: () => undefined });
  store.setItem(KEY, text);
}
/** Write only selectors and hashes before the ordinary journaled create. */
export function recordSpecialRecovery(store: Store, note: SpecialRecovery, active: Binding[]) {
  const record = checked(note);
  const kept = read(store).filter(r => active.some(n => same(r, n)) && r.path.normalize("NFC").toLowerCase() !== note.path.normalize("NFC").toLowerCase());
  write(store, [...kept, record]);
}
export function findSpecialRecovery(store: Store, note: Binding) { return read(store).find(r => same(r, note)); }
export function forgetSpecialRecovery(store: Store, note: Binding) { write(store, read(store).filter(r => !same(r, note))); }

/** Reconstruct a selected part or branch from the exact source before reading the saved note. */
export async function compareSpecialRecovery(record: SpecialRecovery, sourcePath: string, sourceSha256: string,
  conversationId: string, expectedExistingSha256: string, inspect: (selection: SpecialRecovery, path: string, id: string, sha256: string) => Promise<unknown>,
  readNote: (path: string) => Promise<unknown>, isCurrent: () => boolean): Promise<{ expected: string; existing: string; existingSha256: string }> {
  checked(record);
  const current = () => { if (!isCurrent()) throw new Error("Recovery changed. Review it again."); };
  const hash = async (text: string) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text))), n => n.toString(16).padStart(2, "0")).join("");
  if (!HASH.test(expectedExistingSha256) || expectedExistingSha256 === record.content_sha256 || !sourcePath.trim() || sourcePath !== sourcePath.trim() || sourcePath.length > 400 || /[\u0000-\u001f\u007f]/u.test(sourcePath) ||
      sourceSha256 !== record.source_sha256 || !/^.+@(0|[1-9]\d{0,3})$/.test(conversationId) ||
      Number(conversationId.split("@").at(-1)) !== record.position) return invalid();
  current();
  const raw = await inspect(record, sourcePath, conversationId, sourceSha256);
  current();
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return invalid();
  const source = raw as Record<string, unknown>;
  if (source.conversation_id !== conversationId || source.source_sha256 !== sourceSha256 || typeof source.content !== "string" ||
      !source.content || source.content.length > 1_000_000 || (record.kind === "part" ? source.part !== record.part || source.note_sha256 !== record.content_sha256
        : source.branch_id !== record.branch_id || source.content_sha256 !== record.content_sha256) ||
      await hash(source.content) !== record.content_sha256) throw new Error("The exact reviewed source does not match the recovery entry.");
  current();
  const saved = await readNote(record.path);
  current();
  if (!saved || typeof saved !== "object" || Array.isArray(saved)) return invalid();
  const note = saved as Record<string, unknown>;
  if (note.path !== record.path || typeof note.content !== "string" || note.content.length > 1_000_000) return invalid();
  const existingSha256 = await hash(note.content);
  if (existingSha256 !== expectedExistingSha256) throw new Error("The existing Brain note changed. Review it again.");
  current();
  return { expected: source.content, existing: note.content, existingSha256 };
}

/** Resolve the private-free numeric position against a freshly inspected export page. */
export async function locateSpecialConversation(record: SpecialRecovery, path: string, source: string,
  readPage: (path: string, offset: number) => Promise<unknown>, isCurrent: () => boolean): Promise<string> {
  checked(record);
  if (!path || path !== path.trim() || path.length > 400 || source !== record.source_sha256 || !isCurrent()) return invalid();
  const offset = Math.floor(record.position / 200) * 200;
  const raw = await readPage(path, offset);
  if (!isCurrent() || !raw || typeof raw !== "object" || Array.isArray(raw)) return invalid();
  const page = raw as Record<string, unknown>;
  if (page.source_sha256 !== source || page.offset !== offset || !Array.isArray(page.conversations) || page.conversations.length > 200) return invalid();
  const matches = page.conversations.flatMap((item: unknown) => {
    if (!item || typeof item !== "object" || Array.isArray(item)) return [];
    const id = (item as { id?: unknown }).id;
    const match = typeof id === "string" && id.length <= 220 && !/[\u0000-\u001f\u007f]/u.test(id) && /^.+@(0|[1-9]\d{0,3})$/.exec(id);
    return match && Number(match[1]) === record.position ? [id as string] : [];
  });
  if (matches.length !== 1) return invalid();
  return matches[0];
}

/** Return the unreadable sidecar snapshot for explicit owner review. Never read the ordinary journal. */
export function unreadableSpecialRecovery(store: Store): string | null {
  const raw = store.getItem(KEY);
  if (raw === null) return null;
  try { read({ getItem: () => raw, setItem: () => undefined, removeItem: () => undefined }); return null; }
  catch { return raw; }
}

/** Remove only the same unreadable sidecar. Ordinary recovery locks are untouched. */
export function discardUnreadableSpecialRecovery(store: Store, reviewedRaw: string): void {
  if (typeof reviewedRaw !== "string" || store.getItem(KEY) !== reviewedRaw || unreadableSpecialRecovery(store) !== reviewedRaw) {
    throw new Error("Special recovery metadata changed. Review it again.");
  }
  store.removeItem(KEY);
}
