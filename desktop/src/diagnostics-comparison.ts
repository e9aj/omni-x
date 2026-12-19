export type LocalDiagnostics = {
  version: string;
  captured_at: number;
  database_check: "passed" | "failed" | "unavailable";
  queued_jobs: number;
  running_jobs: number;
  active_goals: number;
  queue_items_needing_review: number;
};

const countKeys = ["queued_jobs", "running_jobs", "active_goals", "queue_items_needing_review"] as const;

/** Compare two actual local captures without calling a count change an outcome. */
export function compareLocalDiagnostics(previous: LocalDiagnostics, current: LocalDiagnostics) {
  if (!previous || !current || !Number.isFinite(previous.captured_at) ||
      !Number.isFinite(current.captured_at) || current.captured_at <= previous.captured_at ||
      ![previous.database_check, current.database_check].every((value) =>
        value === "passed" || value === "failed" || value === "unavailable") ||
      ![previous, current].every((item) => countKeys.every((key) =>
        Number.isSafeInteger(item[key]) && item[key] >= 0))) {
    throw new Error("The two local diagnostic captures cannot be compared.");
  }
  return {
    earlier_at: previous.captured_at,
    later_at: current.captured_at,
    database_before: previous.database_check,
    database_after: current.database_check,
    version_changed: previous.version !== current.version,
    counts: countKeys.map((key) => ({ key, earlier: previous[key], later: current[key], change: current[key] - previous[key] })),
  };
}
