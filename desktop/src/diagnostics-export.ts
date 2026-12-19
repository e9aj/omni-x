import type { LocalDiagnostics } from "./diagnostics-comparison";

export const DIAGNOSTIC_EXPORT_FIELDS = [
  "version", "database_check", "captured_at", "queued_jobs", "running_jobs", "active_goals", "queue_items_needing_review",
] as const satisfies readonly (keyof LocalDiagnostics)[];
export type DiagnosticExportField = typeof DIAGNOSTIC_EXPORT_FIELDS[number];
export const DIAGNOSTIC_FIELD_LABELS: Record<DiagnosticExportField, string> = {
  version: "Runtime version", database_check: "Database quick-check result", captured_at: "Capture time",
  queued_jobs: "Queued jobs", running_jobs: "Running jobs", active_goals: "Active goals",
  queue_items_needing_review: "Queued messages needing review",
};

/** Build a deterministic allowlisted export. Extra response fields are never copied. */
export function buildDiagnosticsExport(snapshot: LocalDiagnostics, fields: DiagnosticExportField[]): string {
  if (!snapshot || !Array.isArray(fields) || !fields.length || fields.length > DIAGNOSTIC_EXPORT_FIELDS.length ||
      new Set(fields).size !== fields.length || fields.some((field) => !DIAGNOSTIC_EXPORT_FIELDS.includes(field))) {
    throw new Error("Choose at least one valid diagnostic field.");
  }
  const output: Record<string, string | number> = { format: "omnix-diagnostics-v2" };
  for (const field of DIAGNOSTIC_EXPORT_FIELDS) {
    if (!fields.includes(field)) continue;
    const value = snapshot[field];
    const valid = field === "version" ? typeof value === "string" && /^\d{1,8}\.\d{1,8}\.\d{1,8}(?:[-+][A-Za-z0-9.-]{1,32})?$/.test(value) :
      field === "database_check" ? value === "passed" || value === "failed" || value === "unavailable" :
      field === "captured_at" ? typeof value === "number" && Number.isFinite(value) && value > 0 && value <= 253402300799 :
      typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
    if (!valid) throw new Error("A selected diagnostic field could not be verified.");
    output[field] = value;
  }
  return JSON.stringify(output, null, 2);
}
