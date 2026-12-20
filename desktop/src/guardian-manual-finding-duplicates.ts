import type { SecurityFinding } from "./security-types";

export type ManualFindingDraft = Pick<SecurityFinding, "title" | "severity" | "target" | "source" | "summary" | "recommendation">;

/** Match the complete, trimmed manual entry. The database checks again on save. */
export function matchingManualFindings(findings: SecurityFinding[], draft: ManualFindingDraft): SecurityFinding[] {
  const textKeys = ["title", "target", "source", "summary", "recommendation"] as const;
  if (textKeys.some(key => !draft[key].trim())) return [];
  return findings.filter(finding => finding.severity === draft.severity &&
    textKeys.every(key => finding[key] === draft[key].trim()));
}
