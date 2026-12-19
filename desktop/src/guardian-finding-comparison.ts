import type { SecurityAssessment, SecurityFinding } from "./security-types";

type FindingMetadata = Pick<SecurityFinding, "id" | "title" | "target" | "source" | "severity" | "state">;
export type GuardianFindingSnapshot = { id: string; updated: number; findings: FindingMetadata[] };
export type FindingComparisonKind = "ambiguous" | "only_selected" | "only_current" | "changed" | "same";
export type FindingComparisonRow = {
  title: string; target: string; source: string; kind: FindingComparisonKind;
  selected: FindingMetadata[]; current: FindingMetadata[];
};

const states = ["open", "triaged", "remediation_approved", "fixed", "accepted"];
const severities = ["critical", "high", "medium", "low", "informational"];

/** Retain only comparison metadata from an authenticated saved assessment response. */
export function parseGuardianFindingSnapshot(raw: unknown, expected: Pick<SecurityAssessment, "id" | "updated">): GuardianFindingSnapshot {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid saved assessment response.");
  const item = (raw as { assessment?: Partial<SecurityAssessment> }).assessment;
  if (!item || item.id !== expected.id || item.updated !== expected.updated || !Array.isArray(item.findings) || item.findings.length > 1000) {
    throw new Error("A saved assessment changed or is invalid. Refresh the assessments before comparing.");
  }
  const ids = new Set<string>();
  const findings = item.findings.map((finding): FindingMetadata => {
    const text = (value: unknown, max: number): value is string => typeof value === "string" && !!value.trim() && value.length <= max && !/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u.test(value);
    if (!finding || !text(finding.id, 80) || ids.has(finding.id) || finding.assessment_id !== expected.id ||
        !text(finding.title, 160) || !text(finding.target, 2048) || !text(finding.source, 80) ||
        !severities.includes(finding.severity) || !states.includes(finding.state)) throw new Error("Invalid saved finding metadata.");
    ids.add(finding.id);
    return { id: finding.id, title: finding.title, target: finding.target, source: finding.source, severity: finding.severity, state: finding.state };
  });
  return { id: expected.id, updated: expected.updated, findings };
}

/** Exact metadata matches are candidates only. Duplicate keys are never paired. */
export function compareGuardianFindings(selected: GuardianFindingSnapshot, current: GuardianFindingSnapshot): FindingComparisonRow[] {
  if (selected.id === current.id) throw new Error("Choose two different saved assessments.");
  const groups = new Map<string, FindingComparisonRow>();
  for (const [side, snapshot] of [["selected", selected], ["current", current]] as const) {
    for (const finding of snapshot.findings) {
      const key = JSON.stringify([finding.target, finding.source, finding.title]);
      const row = groups.get(key) ?? { title: finding.title, target: finding.target, source: finding.source, kind: "same", selected: [], current: [] };
      row[side].push(finding); groups.set(key, row);
    }
  }
  for (const row of groups.values()) {
    if (row.selected.length > 1 || row.current.length > 1) row.kind = "ambiguous";
    else if (!row.selected.length) row.kind = "only_current";
    else if (!row.current.length) row.kind = "only_selected";
    else if (row.selected[0].severity !== row.current[0].severity || row.selected[0].state !== row.current[0].state) row.kind = "changed";
  }
  return [...groups.values()].sort((a, b) => a.target.localeCompare(b.target) || a.source.localeCompare(b.source) || a.title.localeCompare(b.title));
}
