import type { GuardianScopeCoverage } from "./guardian-scope-coverage";

type CoverageRow = GuardianScopeCoverage["rows"][number];
export type CoverageComparisonRow = { target: string; method: string; before: CoverageRow | null; after: CoverageRow | null };

/** Compare saved activity counts only. A missing scope cell differs from zero activity. */
export function compareGuardianCoverage(before: GuardianScopeCoverage, after: GuardianScopeCoverage): CoverageComparisonRow[] {
  if (before.assessment_id === after.assessment_id) throw new Error("Choose two different saved assessments.");
  const rows = new Map<string, CoverageComparisonRow>();
  for (const [side, coverage] of [["before", before], ["after", after]] as const) {
    for (const row of coverage.rows) {
      const key = JSON.stringify([row.target, row.method]);
      const entry = rows.get(key) ?? { target: row.target, method: row.method, before: null, after: null };
      if (entry[side]) throw new Error("Duplicate scope coverage row.");
      entry[side] = row;
      rows.set(key, entry);
    }
  }
  return [...rows.values()].sort((a, b) => a.target.localeCompare(b.target) || a.method.localeCompare(b.method));
}
