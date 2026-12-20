import { readScreenNoteRecovery } from "./screen-note-recovery";
import { readMatrixRecovery } from "./studio-matrix-recovery";
import { readMigrationSelectionPlan } from "./migration-selection-plan";
import { readMarkdownRecovery } from "./markdown-migration-recovery";

type RecoveryStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type StorageProvider = () => RecoveryStorage;
export type RecoveryFeature = "screen" | "studio" | "migration";

export function recoveryFeature(section: string, selection: string): RecoveryFeature | null {
  if (section === "Tools & Skills" && selection === "Hands") return "screen";
  if (section === "Studio") return "studio";
  if (section === "Memory") return "migration";
  return null;
}

function readSafely<T>(read: () => T, fallback: T, issue: string): { value: T; issue: string } {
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

export function loadMigrationRecovery(storage: StorageProvider, readMigrationRecovery: typeof import("./migration-recovery").readMigrationRecovery) {
  return {
    plan: readSafely(() => readMigrationSelectionPlan(storage()), null,
      "Saved selection plan could not be read. Clear it explicitly before saving another."),
    conversation: readSafely(() => readMigrationRecovery(storage()), [],
      "Conversation recovery metadata could not be read. Inspect Brain before clearing it; new imports are paused."),
    markdown: readSafely(() => readMarkdownRecovery(storage()), [],
      "Markdown recovery metadata could not be read. Inspect Brain before clearing it; new Markdown imports are paused."),
  };
}
