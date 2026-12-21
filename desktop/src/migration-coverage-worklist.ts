import { MIGRATION_EXCLUSION_LABELS, parseMigrationCoverage, type MigrationCoverage, type MigrationExclusion } from "./migration-coverage";

export type MigrationWorklistFilter = "all" | "truncated" | MigrationExclusion;

/** A local review worklist containing positions and fixed reasons only. */
export function migrationCoverageWorklist(coverage: MigrationCoverage, source: string, filter: MigrationWorklistFilter = "all"): string {
  if (filter !== "all" && filter !== "truncated" && !Object.hasOwn(MIGRATION_EXCLUSION_LABELS, filter)) throw new Error("Invalid worklist filter.");
  const checked = parseMigrationCoverage(coverage, source);
  const rows = checked.pages.flatMap(page => [
    ...page.skipped_rows.map(row => ({ source_row: row.index + 1, issue: row.reason })),
    ...page.truncated_rows.map(index => ({ source_row: index + 1, issue: "truncated" })),
  ]).filter(row => filter === "all" || row.issue === filter).sort((a, b) => a.source_row - b.source_row);
  return JSON.stringify({ format: "omnix-migration-coverage-worklist-v1", source_sha256: source,
    source_rows: checked.rows, issue_filter: filter, rows }, null, 2) + "\n";
}
