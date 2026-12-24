import { MIGRATION_EXCLUSION_LABELS, parseMigrationCoverage, type MigrationCoverage, type MigrationExclusion } from "./migration-coverage";

export type MigrationWorklistFilter = "all" | "truncated" | MigrationExclusion;

/** Accept only an unchanged exported worklist for the freshly checked source. */
export function verifyMigrationCoverageWorklist(text: string, coverage: MigrationCoverage, source: string): {
  filter: MigrationWorklistFilter; truncatedRows: number[]; rowCount: number;
} {
  const invalid = (): never => { throw new Error("The worklist does not match the current export coverage."); };
  if (text.length > 1_000_000) return invalid();
  let parsed: unknown;
  try { parsed = JSON.parse(text); } catch { return invalid(); }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return invalid();
  const filter = (parsed as { issue_filter?: unknown }).issue_filter;
  if (typeof filter !== "string" || (filter !== "all" && filter !== "truncated" && !Object.hasOwn(MIGRATION_EXCLUSION_LABELS, filter))) return invalid();
  const expected = JSON.parse(migrationCoverageWorklist(coverage, source, filter as MigrationWorklistFilter));
  if (JSON.stringify(parsed) !== JSON.stringify(expected)) return invalid();
  const rows = expected.rows as { source_row: number; issue: string }[];
  return { filter: filter as MigrationWorklistFilter, rowCount: rows.length,
    truncatedRows: rows.filter(row => row.issue === "truncated").map(row => row.source_row - 1) };
}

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
