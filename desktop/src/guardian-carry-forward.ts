import type { SecurityAssessment, SecurityFinding } from "./security-types";

export type CarryForwardDraft = Pick<SecurityFinding, "title" | "severity" | "summary" | "recommendation">;
export function prepareGuardianCarryForward(destination: SecurityAssessment, source: SecurityAssessment, finding: SecurityFinding,
  draft: CarryForwardDraft, now = Date.now() / 1000) {
  const clean = (value: string, max: number, multiline = false) => typeof value === "string" && !!value.trim() && value.length <= max &&
    !(multiline ? /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u : /[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u).test(value);
  if (destination.id === source.id || finding.assessment_id !== source.id || !source.findings.some((item) => item.id === finding.id && item.updated === finding.updated && item.target === finding.target) ||
      !["authorised", "active", "paused"].includes(destination.state) || !destination.authorization_expires || destination.authorization_expires <= now ||
      !destination.targets.includes(finding.target) || ![destination.updated, source.updated, finding.updated].every((n) => Number.isFinite(n) && n > 0) ||
      !clean(draft.title, 160) || !clean(draft.summary, 2000, true) || !clean(draft.recommendation, 2000, true) ||
      !["critical", "high", "medium", "low", "informational"].includes(draft.severity)) throw new Error("Choose a current authorised destination with the exact original target and complete bounded finding text.");
  return { source_assessment_id: source.id, source_finding_id: finding.id, expected_source_updated: source.updated,
    expected_finding_updated: finding.updated, expected_destination_updated: destination.updated,
    title: draft.title.trim(), severity: draft.severity, summary: draft.summary.trim(), recommendation: draft.recommendation.trim() };
}

export function guardianCarryForwardMatches(review: ReturnType<typeof prepareGuardianCarryForward>, destination: SecurityAssessment,
  source: SecurityAssessment, finding: SecurityFinding, draft: CarryForwardDraft): boolean {
  try { return JSON.stringify(review) === JSON.stringify(prepareGuardianCarryForward(destination, source, finding, draft)); }
  catch { return false; }
}
