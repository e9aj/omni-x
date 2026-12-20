import type { SecurityAssessment, SecurityFinding } from "./security-types";

export type FindingCorrectionDraft = Pick<SecurityFinding, "title" | "severity" | "summary" | "recommendation">;

export function canCorrectFinding(assessment: SecurityAssessment, finding: SecurityFinding, now = Date.now() / 1000): boolean {
  return finding.assessment_id === assessment.id && assessment.findings.some((item) => item.id === finding.id && item.updated === finding.updated) &&
    ["authorised", "active", "paused"].includes(assessment.state) && !!assessment.authorization_expires &&
    assessment.authorization_expires > now && ["open", "triaged"].includes(finding.state) &&
    !finding.remediation && !finding.risk_acceptance && !finding.latest_retest &&
    !/^(omni-x|imported sarif|imported bandit|carry-forward )/i.test(finding.source);
}

export function prepareFindingCorrection(assessment: SecurityAssessment, finding: SecurityFinding, draft: FindingCorrectionDraft) {
  const text = (value: string, limit: number, multiline = false) => typeof value === "string" && !!value.trim() &&
    value.length <= limit && !(multiline ? /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u :
      /[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/u).test(value);
  if (!canCorrectFinding(assessment, finding) || ![assessment.updated, finding.updated].every((value) => Number.isFinite(value) && value > 0) ||
      !text(draft.title, 160) || !text(draft.summary, 2000, true) || !text(draft.recommendation, 2000, true) ||
      !["critical", "high", "medium", "low", "informational"].includes(draft.severity)) {
    throw new Error("A current authorised manual finding and complete bounded text are required.");
  }
  const clean = { title: draft.title.trim(), severity: draft.severity, summary: draft.summary.trim(), recommendation: draft.recommendation.trim() };
  if (Object.entries(clean).every(([key, value]) => finding[key as keyof FindingCorrectionDraft] === value)) {
    throw new Error("Change at least one finding field.");
  }
  return { ...clean, expected_updated: finding.updated, expected_assessment_updated: assessment.updated };
}

export function findingCorrectionMatches(review: ReturnType<typeof prepareFindingCorrection>, assessment: SecurityAssessment,
  finding: SecurityFinding, draft: FindingCorrectionDraft): boolean {
  try { return JSON.stringify(review) === JSON.stringify(prepareFindingCorrection(assessment, finding, draft)); }
  catch { return false; }
}
