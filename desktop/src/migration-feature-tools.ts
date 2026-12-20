import { readSafely } from "./startup-recovery";
import { readMigrationSelectionPlan } from "./migration-selection-plan";
import { readMarkdownRecovery } from "./markdown-migration-recovery";
import { readMigrationRecovery } from "./migration-recovery";

// Loaded only when the migration workspace opens. Keep the complete set of
// review and recovery checks together so no import can bypass journal loading.
export * from "./migration-recovery";
export * from "./migration-batch";
export * from "./migration-excerpt";
export * from "./migration-full-review";
export * from "./migration-destination-preflight";
export * from "./migration-selection-plan";
export * from "./markdown-migration-recovery";

export function loadMigrationRecovery(storage: () => Pick<Storage, "getItem" | "setItem" | "removeItem">) {
  return {
    plan: readSafely(() => readMigrationSelectionPlan(storage()), null,
      "Saved selection plan could not be read. Clear it explicitly before saving another."),
    conversation: readSafely(() => readMigrationRecovery(storage()), [],
      "Conversation recovery metadata could not be read. Inspect Brain before clearing it; new imports are paused."),
    markdown: readSafely(() => readMarkdownRecovery(storage()), [],
      "Markdown recovery metadata could not be read. Inspect Brain before clearing it; new Markdown imports are paused."),
  };
}
