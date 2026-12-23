import type { SecurityAssessment } from "./security-types";

export type GuardianScopeCoverage = {
  assessment_id: string; updated: number; provenance: string;
  rows: Array<{ target: string; method: string; recorded: number; partial: number; unverified_imports: number }>;
};

export type CoverageFilter = "all" | "missing" | "partial" | "imports";

/** Filter the reviewed snapshot locally without changing the scope used for planning. */
export function filterGuardianCoverage(rows: GuardianScopeCoverage["rows"], filter: CoverageFilter, query: string) {
  const needle = query.trim().toLowerCase();
  return rows.filter((row) => {
    const matches = !needle || `${row.target} ${row.method.replaceAll("_", " ")}`.toLowerCase().includes(needle);
    return matches && (filter === "all" || filter === "missing" && row.recorded === 0
      || filter === "partial" && row.partial > 0 || filter === "imports" && row.unverified_imports > 0);
  });
}

/** Accept only the exact saved scope and bounded activity counts. */
export function parseGuardianScopeCoverage(value: unknown, assessment: Pick<SecurityAssessment, "id" | "updated" | "targets" | "methods">): GuardianScopeCoverage {
  if (!value || typeof value !== "object") throw new Error("Invalid scope coverage response.");
  const data = value as GuardianScopeCoverage;
  if (data.assessment_id !== assessment.id || data.updated !== assessment.updated ||
      data.provenance !== "saved_activity_not_complete_or_independently_verified" ||
      !Array.isArray(data.rows) || data.rows.length > 260 ||
      data.rows.length !== assessment.targets.length * assessment.methods.length) {
    throw new Error("The saved assessment changed. Refresh it before reviewing coverage.");
  }
  const seen = new Set<string>();
  for (const row of data.rows) {
    if (!row || !assessment.targets.includes(row.target) || !assessment.methods.includes(row.method) ||
        ![row.recorded, row.partial, row.unverified_imports].every((n) => Number.isInteger(n) && n >= 0 && n <= 120) ||
        row.partial > row.recorded || row.unverified_imports > row.recorded) throw new Error("Invalid scope coverage row.");
    const key = JSON.stringify([row.target, row.method]);
    if (seen.has(key)) throw new Error("Duplicate scope coverage row.");
    seen.add(key);
  }
  return data;
}
