import { selectedGuardianReportStillCurrent, type SelectedReport } from "./guardian-selected-report";

const KEY = "omnix-guardian-brain-report-recovery-v1";
export const GUARDIAN_REPORT_JOURNAL_EVENT = "omnix-guardian-report-journal-changed";
const HASH = /^[a-f0-9]{64}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export type GuardianReportLock = { path: string; sha256: string; assessmentId: string; updated: number };

export function guardianReportPath(path: string): string {
  const parts = typeof path === "string" ? path.split("/") : [];
  if (!parts.length || path.length > 400 || !path.endsWith(".md") || path !== path.trim() ||
      parts.some((part, index) => {
        const stem = index === parts.length - 1 ? part.slice(0, -3) : part;
        return !/^[A-Za-z0-9_-]{1,120}$/.test(stem) || /^(con|prn|aux|nul|conin\$|conout\$|com[1-9]|lpt[1-9])$/i.test(stem);
      }) || ["attachments", ".history"].includes(parts[0].toLowerCase())) throw new Error("Choose a safe relative Brain Markdown path.");
  return path;
}
function key(path: string) { return path.normalize("NFC").toLowerCase(); }
function checked(raw: unknown): GuardianReportLock {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Report recovery metadata is invalid.");
  const r = raw as GuardianReportLock;
  if (Object.keys(r).sort().join(",") !== "assessmentId,path,sha256,updated" || typeof r.path !== "string" ||
      typeof r.sha256 !== "string" || !HASH.test(r.sha256) || typeof r.assessmentId !== "string" || !UUID.test(r.assessmentId) ||
      typeof r.updated !== "number" || !Number.isFinite(r.updated) || r.updated <= 0) throw new Error("Report recovery metadata is invalid.");
  guardianReportPath(r.path);
  return { path: r.path, sha256: r.sha256, assessmentId: r.assessmentId, updated: r.updated };
}
export function readGuardianReportLocks(store: Store): GuardianReportLock[] {
  const raw = store.getItem(KEY);
  if (raw === null) return [];
  if (raw.length > 16000) throw new Error("Report recovery metadata is invalid.");
  const value: unknown = JSON.parse(raw);
  if (!Array.isArray(value) || value.length > 10) throw new Error("Report recovery metadata is invalid.");
  const locks = value.map(checked);
  if (new Set(locks.map((lock) => key(lock.path))).size !== locks.length) throw new Error("Report recovery metadata is invalid.");
  return locks;
}
function write(store: Store, locks: GuardianReportLock[]) {
  const raw = JSON.stringify(locks.map(checked));
  readGuardianReportLocks({ getItem: () => raw, setItem: () => undefined, removeItem: () => undefined });
  if (locks.length) store.setItem(KEY, raw); else store.removeItem(KEY);
}
function same(a: GuardianReportLock, b: GuardianReportLock) { return JSON.stringify(a) === JSON.stringify(b); }
async function withJournalGuard<T>(action: () => Promise<T>): Promise<T> {
  if (!globalThis.navigator?.locks) throw new Error("Safe report recovery is unavailable.");
  return navigator.locks.request(KEY, { ifAvailable: true }, async (lock) => {
    if (!lock) throw new Error("Another report operation is in progress.");
    return action();
  });
}
async function digest(text: string): Promise<string> {
  if (!globalThis.crypto?.subtle || typeof text !== "string" || text.length > 500_000) throw new Error("Report fingerprint is unavailable.");
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
async function noteHash(path: string, read: (path: string) => Promise<unknown>): Promise<string | null> {
  const note = await readNote(path, read);
  return note === null ? null : digest(note);
}
async function readNote(path: string, read: (path: string) => Promise<unknown>): Promise<string | null> {
  let raw: unknown;
  try { raw = await read(path); }
  catch (error) {
    if (error === "Brain note not found" || error instanceof Error && error.message === "Brain note not found") return null;
    throw new Error("The Brain note could not be checked.");
  }
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("The Brain note could not be checked.");
  const note = raw as { path?: unknown; content?: unknown };
  if (note.path !== path || typeof note.content !== "string") throw new Error("The Brain note could not be checked.");
  if (note.content.length > 500_000) throw new Error("The Brain note could not be checked.");
  return note.content;
}

/** Save a separately reviewed report, retaining a metadata-only lock on uncertainty. */
export async function saveGuardianReportToBrain(options: {
  report: SelectedReport; path: string; store: Store; assessment: () => Promise<unknown>;
  read: (path: string) => Promise<unknown>; create: (path: string, text: string) => Promise<unknown>; isCurrent: () => boolean;
}): Promise<GuardianReportLock> {
  return withJournalGuard(() => saveReport(options));
}
async function saveReport(options: Parameters<typeof saveGuardianReportToBrain>[0]): Promise<GuardianReportLock> {
  const { path, store, read, create } = options;
  const report = { ...options.report, ids: [...options.report.ids], fields: [...options.report.fields] };
  const current = () => { if (!options.isCurrent()) throw new Error("The report review changed."); };
  guardianReportPath(path); current();
  if (!selectedGuardianReportStillCurrent(report, await options.assessment())) throw new Error("The saved assessment changed. Review the report again.");
  current();
  if (await noteHash(path, read) !== null) throw new Error("A Brain note already exists at that path.");
  const lock = checked({ path, sha256: await digest(report.text), assessmentId: report.assessmentId, updated: report.updated });
  current();
  const locks = readGuardianReportLocks(store);
  if (locks.length >= 10 || locks.some((item) => key(item.path) === key(path))) throw new Error("This destination is locked or the recovery list is full.");
  write(store, [...locks, lock]);
  current();
  const receipt = await create(path, report.text);
  if (!receipt || typeof receipt !== "object" || (receipt as { path?: unknown }).path !== path) throw new Error("The create outcome is unconfirmed.");
  if (await noteHash(path, read) !== lock.sha256) throw new Error("The create outcome is unconfirmed.");
  current();
  releaseGuardianReportLock(store, lock);
  return lock;
}

/** Read-only check. A separate owner action may release the exact reviewed lock. */
export async function inspectGuardianReportLock(store: Store, lock: GuardianReportLock,
  read: (path: string) => Promise<unknown>): Promise<{ state: "absent" | "exact" | "different"; sha256: string | null }> {
  return withJournalGuard(() => inspectLock(store, lock, read));
}
async function inspectLock(store: Store, lock: GuardianReportLock,
  read: (path: string) => Promise<unknown>): Promise<{ state: "absent" | "exact" | "different"; sha256: string | null }> {
  if (!readGuardianReportLocks(store).some((item) => same(item, lock))) throw new Error("The recovery lock changed.");
  const sha256 = await noteHash(lock.path, read);
  if (!readGuardianReportLocks(store).some((item) => same(item, lock))) throw new Error("The recovery lock changed.");
  return { state: sha256 === null ? "absent" : sha256 === lock.sha256 ? "exact" : "different", sha256 };
}
function releaseGuardianReportLock(store: Store, lock: GuardianReportLock) {
  const locks = readGuardianReportLocks(store);
  if (!locks.some((item) => same(item, lock))) throw new Error("The recovery lock changed.");
  write(store, locks.filter((item) => !same(item, lock)));
}
export async function settleGuardianReportLock(store: Store, lock: GuardianReportLock, reviewedSha256: string | null,
  read: (path: string) => Promise<unknown>): Promise<void> {
  return withJournalGuard(async () => {
    const fresh = await inspectLock(store, lock, read);
    if (fresh.sha256 !== reviewedSha256) throw new Error("The Brain note changed. Check it again.");
    releaseGuardianReportLock(store, lock);
  });
}

/** Reveal a different local note only after an explicit review request. Nothing is persisted. */
export async function reviewGuardianReportConflict(store: Store, lock: GuardianReportLock,
  read: (path: string) => Promise<unknown>): Promise<{ content: string; sha256: string }> {
  return withJournalGuard(async () => {
    if (!readGuardianReportLocks(store).some((item) => same(item, lock))) throw new Error("The recovery lock changed.");
    const content = await readNote(lock.path, read);
    if (content === null) throw new Error("The Brain note changed. Check it again.");
    const sha256 = await digest(content);
    if (sha256 === lock.sha256 || !readGuardianReportLocks(store).some((item) => same(item, lock))) {
      throw new Error("The recovery state changed. Check it again.");
    }
    return { content, sha256 };
  });
}

/** Explicit recovery for an unreadable journal. It never accesses or changes notes. */
export async function discardInvalidGuardianReportLocks(store: Store): Promise<void> {
  return withJournalGuard(async () => {
    const raw = store.getItem(KEY);
    if (raw === null) throw new Error("The recovery state changed.");
    let invalid = false;
    try { readGuardianReportLocks(store); } catch { invalid = true; }
    if (!invalid || store.getItem(KEY) !== raw) throw new Error("The recovery state changed.");
    store.removeItem(KEY);
  });
}
