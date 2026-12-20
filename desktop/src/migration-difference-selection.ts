import { migrationRecoveryDifferences } from "./migration-recovery-differences";

/** Build an unsaved reconciliation from explicitly selected original ranges. */
export function prepareMigrationReconciliation(original: string, existing: string, selected: number[]): string {
  const changes = migrationRecoveryDifferences(original, existing);
  if (!Array.isArray(selected) || !selected.length || new Set(selected).size !== selected.length ||
      selected.some(index => !Number.isSafeInteger(index) || index < 0 || index >= changes.length)) throw new Error("Select valid differences.");
  const a = original.split("\n");
  let result = existing.split("\n");
  for (const index of [...selected].sort((x, y) => y - x)) {
    const change = changes[index];
    result = result.slice(0, change.existingStart).concat(a.slice(change.originalStart, change.originalEnd), result.slice(change.existingEnd));
  }
  const text = result.join("\n");
  if (text.length > 500_000) throw new Error("Reconciled text exceeds the local limit.");
  return text;
}
