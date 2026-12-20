import { parseMigrationCoverage, type MigrationCoverage } from "./migration-coverage";

/** A local review worklist containing positions and fixed reasons only. */
export function migrationCoverageWorklist(coverage: MigrationCoverage, source: string): string {
  const checked = parseMigrationCoverage(coverage, source);
  const rows = checked.pages.flatMap(page => [
    ...page.skipped_rows.map(row => ({ source_row: row.index + 1, issue: row.reason })),
    ...page.truncated_rows.map(index => ({ source_row: index + 1, issue: "truncated" })),
  ]).sort((a, b) => a.source_row - b.source_row);
  return JSON.stringify({ format: "omnix-migration-coverage-worklist-v1", source_sha256: source,
    source_rows: checked.rows, rows }, null, 2) + "\n";
}
