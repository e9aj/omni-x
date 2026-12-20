export const MIGRATION_EXCLUSION_LABELS = {
  invalid_row: "Invalid export row",
  unsupported_structure: "Unsupported or invalid conversation structure",
  ambiguous_branch: "Missing or ambiguous active branch",
  no_visible_text: "No supported visible user or assistant text",
} as const;
export type MigrationExclusion = keyof typeof MIGRATION_EXCLUSION_LABELS;
export type MigrationExclusions = Record<MigrationExclusion, number>;
export type MigrationSkippedRow = { index: number; reason: MigrationExclusion };

export type MigrationCoverage = {
  source_sha256: string; rows: number; supported: number; skipped: number; truncated: number;
  pages: Array<{ offset: number; rows: number; supported: number; truncated: number; exclusions: MigrationExclusions; skipped_rows: MigrationSkippedRow[] }>;
};

/** Reject inconsistent or unexpected local coverage responses. */
export function parseMigrationCoverage(value: unknown, source: string): MigrationCoverage {
  const invalid = (): never => { throw new Error("The export coverage result could not be verified."); };
  const keys = (object: Record<string, unknown>, expected: string[]) =>
    Object.keys(object).sort().join(",") === [...expected].sort().join(",");
  const count = (n: unknown): n is number => Number.isSafeInteger(n) && (n as number) >= 0 && (n as number) <= 10_000;
  if (!value || typeof value !== "object" || Array.isArray(value) || !/^[a-f0-9]{64}$/.test(source)) return invalid();
  const result = value as Record<string, unknown>;
  if (!keys(result, ["source_sha256", "rows", "supported", "skipped", "truncated", "pages"]) ||
      result.source_sha256 !== source || !count(result.rows) || !count(result.supported) ||
      !count(result.skipped) || !count(result.truncated) || result.supported + result.skipped !== result.rows ||
      result.truncated > result.supported || !Array.isArray(result.pages) || result.pages.length !== Math.ceil(result.rows / 200)) return invalid();
  let supported = 0, truncated = 0;
  for (let index = 0; index < result.pages.length; index++) {
    const raw: unknown = result.pages[index];
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return invalid();
    const page = raw as Record<string, unknown>;
    if (!keys(page, ["offset", "rows", "supported", "truncated", "exclusions", "skipped_rows"]) || page.offset !== index * 200 ||
        page.rows !== Math.min(200, result.rows - index * 200) || !count(page.supported) ||
        !count(page.truncated) || page.supported > (page.rows as number) || page.truncated > page.supported) return invalid();
    const reasons = page.exclusions;
    if (!reasons || typeof reasons !== "object" || Array.isArray(reasons)) return invalid();
    const exclusionCounts = reasons as Record<string, unknown>;
    const reasonKeys = Object.keys(MIGRATION_EXCLUSION_LABELS);
    if (!keys(exclusionCounts, reasonKeys) || !reasonKeys.every((key) => count(exclusionCounts[key])) ||
        reasonKeys.reduce((sum, key) => sum + (exclusionCounts[key] as number), 0) !== (page.rows as number) - page.supported) return invalid();
    if (!Array.isArray(page.skipped_rows) || page.skipped_rows.length !== (page.rows as number) - page.supported) return invalid();
    const observed = Object.fromEntries(reasonKeys.map((key) => [key, 0])) as Record<string, number>;
    let previous = (page.offset as number) - 1;
    for (const rawRow of page.skipped_rows as unknown[]) {
      if (!rawRow || typeof rawRow !== "object" || Array.isArray(rawRow)) return invalid();
      const row = rawRow as Record<string, unknown>;
      if (!keys(row, ["index", "reason"]) || !Number.isSafeInteger(row.index) ||
          (row.index as number) <= previous || (row.index as number) >= (page.offset as number) + (page.rows as number) ||
          typeof row.reason !== "string" || !Object.hasOwn(MIGRATION_EXCLUSION_LABELS, row.reason)) return invalid();
      previous = row.index as number;
      observed[row.reason]++;
    }
    if (reasonKeys.some((key) => observed[key] !== exclusionCounts[key])) return invalid();
    supported += page.supported;
    truncated += page.truncated;
  }
  if (supported !== result.supported || truncated !== result.truncated) return invalid();
  return result as MigrationCoverage;
}

/** An exact, local report of row positions and fixed reasons only. */
export function migrationCoverageReport(coverage: MigrationCoverage, reason: MigrationExclusion | "all"):
  string {
  const checked = parseMigrationCoverage(coverage, coverage.source_sha256);
  if (reason !== "all" && !Object.hasOwn(MIGRATION_EXCLUSION_LABELS, reason)) throw new Error("Invalid exclusion filter.");
  const rows = checked.pages.flatMap((page) => page.skipped_rows)
    .filter((row) => reason === "all" || row.reason === reason)
    .map((row) => ({ source_row: row.index + 1, reason: row.reason }));
  return JSON.stringify({ format: "omnix-migration-coverage-v1", source_sha256: checked.source_sha256,
    source_rows: checked.rows, supported: checked.supported, skipped: checked.skipped, reason_filter: reason, rows }, null, 2) + "\n";
}
