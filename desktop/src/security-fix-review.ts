import type { SecurityAssessment, SecurityFinding } from "./security-types";

/** Exact in-window review identity. Saved evidence remains user-attested. */
export function securityFixReviewSnapshot(assessment: SecurityAssessment, finding: SecurityFinding): string | null {
  const remediation = finding.remediation;
  if (!assessment.id || assessment.state === "draft" || assessment.state === "closed" ||
      finding.assessment_id !== assessment.id || finding.state !== "remediation_approved" ||
      !Number.isFinite(finding.updated) || finding.updated <= 0 || !remediation ||
      !remediation.owner.trim() || !remediation.plan.trim() || !remediation.verification_note.trim() ||
      !remediation.verification_current || remediation.approval_current !== true || (finding.latest_retest &&
        (finding.latest_retest.outcome !== "pass" || finding.latest_retest.after_plan_approval !== true))) return null;
  return JSON.stringify([assessment.id, assessment.state, finding.id, finding.updated, finding.state,
    finding.title, finding.severity, finding.target, finding.summary, finding.recommendation,
    remediation.owner, remediation.due_date, remediation.plan, remediation.verification_note, remediation.updated]);
}

export function securityFixReviewMatches(snapshot: string | null, assessment: SecurityAssessment, finding: SecurityFinding): boolean {
  return !!snapshot && snapshot === securityFixReviewSnapshot(assessment, finding);
}
