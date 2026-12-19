import type { SecurityAssessment, SecurityFinding } from "./security-types";

/** Bind approval to the exact saved plan and finding currently displayed. */
export function securityPlanReviewSnapshot(assessment: SecurityAssessment, finding: SecurityFinding): string | null {
  const remediation = finding.remediation;
  if (!assessment.id || assessment.state === "draft" || assessment.state === "closed" ||
      finding.assessment_id !== assessment.id || finding.state !== "triaged" ||
      !finding.id || !Number.isFinite(finding.updated) || finding.updated <= 0 ||
      !remediation || !remediation.owner.trim() || !remediation.plan.trim()) return null;
  return JSON.stringify([assessment.id, assessment.state, finding.id, finding.updated, finding.state,
    finding.title, finding.severity, finding.target, finding.summary, finding.recommendation,
    remediation.owner, remediation.due_date, remediation.plan, remediation.updated]);
}

export function securityPlanReviewMatches(snapshot: string | null, assessment: SecurityAssessment, finding: SecurityFinding): boolean {
  return !!snapshot && snapshot === securityPlanReviewSnapshot(assessment, finding);
}
