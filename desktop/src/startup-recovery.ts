import { readScreenNoteRecovery } from "./screen-note-recovery";
import { readMatrixRecovery } from "./studio-matrix-recovery";

type RecoveryStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type StorageProvider = () => RecoveryStorage;
export type RecoveryFeature = "screen" | "studio" | "migration";

export function recoveryFeature(section: string, selection: string): RecoveryFeature | null {
  if (section === "Tools & Skills" && selection === "Hands") return "screen";
  if (section === "Studio") return "studio";
  if (section === "Memory") return "migration";
  return null;
}

export function readSafely<T>(read: () => T, fallback: T, issue: string): { value: T; issue: string } {
  try { return { value: read(), issue: "" }; }
  catch { return { value: fallback, issue }; }
}

export function loadScreenRecovery(storage: StorageProvider) {
  return readSafely(() => readScreenNoteRecovery(storage()), [],
    "Screen note recovery metadata could not be read. Review Brain before clearing it; new Screen note creation is paused.");
}

export function loadStudioRecovery(storage: StorageProvider) {
  return readSafely(() => readMatrixRecovery(storage()), [],
    "Matrix recovery metadata could not be read. New matrix saves are paused.");
}
