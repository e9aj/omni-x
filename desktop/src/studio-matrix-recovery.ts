import type { UnconfirmedStudioNote } from "./studio-save-recovery";

type RecoveryStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export const MATRIX_RECOVERY_KEY = "omnix-studio-matrix-recovery-v1";
const digest = /^[a-f0-9]{64}$/;
const destinationKey = (path: string) => path.replaceAll("\\", "/").normalize("NFC").toLocaleLowerCase("en-US");

export function matrixDestinationAvailable(path: string, pending: UnconfirmedStudioNote[], savedPath = ""): boolean {
  if (pending.length >= 5 || !path || path.length > 400 || !/\.md$/i.test(path) || path.includes("\\") ||
      /[\u0000-\u001f\u007f]/u.test(path) || /^[A-Za-z]:/.test(path) ||
      path.startsWith("/") || path.split(/[\\/]/).some((part) => !part || part === "." || part === "..")) return false;
  const key = destinationKey(path);
  return (!savedPath || key !== destinationKey(savedPath)) && !pending.some((item) => destinationKey(item.path) === key);
}

export function readMatrixRecovery(store: RecoveryStore): UnconfirmedStudioNote[] {
  const raw = store.getItem(MATRIX_RECOVERY_KEY);
  if (raw === null) return [];
  if (raw.length > 4_000) throw new Error("Matrix recovery metadata is unreadable.");
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Matrix recovery metadata is unreadable.");
  const record = value as Record<string, unknown>;
  if (Object.keys(record).sort().join(",") !== "notes,version" || record.version !== 1 ||
      !Array.isArray(record.notes) || record.notes.length > 5) throw new Error("Matrix recovery metadata is unreadable.");
  const notes: UnconfirmedStudioNote[] = [];
  for (const item of record.notes) {
    if (!item || typeof item !== "object" || Array.isArray(item)) throw new Error("Matrix recovery metadata is unreadable.");
    const note = item as Record<string, unknown>;
    if (Object.keys(note).sort().join(",") !== "content_sha256,path" || typeof note.path !== "string" ||
        typeof note.content_sha256 !== "string" || !digest.test(note.content_sha256) ||
        !matrixDestinationAvailable(note.path, notes)) throw new Error("Matrix recovery metadata is unreadable.");
    notes.push({ path: note.path, content_sha256: note.content_sha256 });
  }
  return notes;
}

export function writeMatrixRecovery(store: RecoveryStore, notes: UnconfirmedStudioNote[]): void {
  const payload = JSON.stringify({ version: 1, notes: notes.map(({ path, content_sha256 }) => ({ path, content_sha256 })) });
  readMatrixRecovery({ getItem: () => payload, setItem: () => undefined, removeItem: () => undefined });
  if (notes.length) store.setItem(MATRIX_RECOVERY_KEY, payload);
  else store.removeItem(MATRIX_RECOVERY_KEY);
}

export function matrixRecoveryMatches(left: UnconfirmedStudioNote[], right: UnconfirmedStudioNote[]): boolean {
  return left.length === right.length && left.every((note, index) =>
    note.path === right[index].path && note.content_sha256 === right[index].content_sha256);
}

/** Never replace a different window's recovery record. */
export function replaceMatrixRecovery(store: RecoveryStore, expected: UnconfirmedStudioNote[], next: UnconfirmedStudioNote[]): void {
  if (!matrixRecoveryMatches(readMatrixRecovery(store), expected)) throw new Error("Matrix recovery changed in another window.");
  writeMatrixRecovery(store, next);
}
